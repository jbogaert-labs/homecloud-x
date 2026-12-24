"""Vehicles of Home beyond the basics (docs/thuis.md, "Vehicles" and "Sharing"): reminders on the
odometer, the planning board, parts in stock, attachments, charging, the CSV and sharing."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.main import app
from app.models import HomeItem, HomeLog, HomeShare, Notification, Share
from app.plugins import catalog, runtime
from app.thuis import herinneringen as H
from app.thuis import voertuig
from tests.factories import maker
from tests.test_files import new_user

pytestmark = pytest.mark.anyio
V = "/api/v1/thuis/voertuigen"
P = "/api/v1/thuis/planten"
PLAN = "/api/v1/thuis/voertuigplan"
TODAY = date.today()


def day(delta: int) -> str:
    return (TODAY + timedelta(days=delta)).isoformat()


@pytest.fixture
async def rt(settings, client, monkeypatch):
    async def nothing(*_a, **_k):
        return None

    monkeypatch.setattr(H, "sync_agenda_soon", nothing)
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def car(client, headers, **data) -> str:
    r = await client.post(V, json={"title": "Golf", "data": data}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def log(client, headers, item: str, kind: str, at: str, **data) -> dict:
    body = {"kind": kind, "at": at, "data": data}
    r = await client.post(f"{V}/{item}/log", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


async def get(client, headers, path: str) -> dict:
    r = await client.get(path, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def user_id(client, headers) -> str:
    return (await get(client, headers, "/api/v1/auth/me"))["id"]


def test_manifest():
    assert catalog.by_id()["thuis-voertuigen"].migrations == ("0077",)


def test_estimate():
    points = [(TODAY - timedelta(days=100), 10_000.0), (TODAY, 15_000.0)]
    assert voertuig.per_day(points) == 50
    assert voertuig.estimate(points, 16_000) == (TODAY + timedelta(days=20), False)
    assert voertuig.estimate(points, 12_000) == (TODAY, True)
    # One reading, or readings on the same day, say nothing about the pace
    assert voertuig.estimate(points[1:], 16_000) == (None, False)
    # The pace of the last year counts, not that of five years ago
    old = [(TODAY - timedelta(days=2000), 0.0), *points]
    assert voertuig.per_day(old) == 50
    assert voertuig.km_text(120000) == "120.000 km"


async def test_service_on_odometer(client, admin, settings, rt):
    headers, _ = admin
    v = await car(client, headers, onderhoud_elke_km=15000)
    await log(client, headers, v, "onderhoud", day(-300), km=100_000, kost=200)
    one = await get(client, headers, f"{V}/{v}")
    # One reading: the next service is known, the day is not
    assert one["summary"]["service_km"] == 115_000 and one["reminders"] == []
    await log(client, headers, v, "km", day(-100), km=110_000)
    one = await get(client, headers, f"{V}/{v}")
    [r] = one["reminders"]
    assert r["key"] == "onderhoud_km" and r["due"] == day(0)
    assert r["title"] == "Onderhoud Golf (± 115.000 km)"
    assert await H.run_round(settings) == 1

    # A slightly different estimate does not notify again
    await log(client, headers, v, "km", day(-1), km=114_900)
    [r] = (await get(client, headers, f"{V}/{v}"))["reminders"]
    assert r["due"] != day(0) and await H.run_round(settings) == 0
    # Passing the mark does
    await log(client, headers, v, "tank", day(0), km=115_100, liters=40, prijs=70)
    [r] = (await get(client, headers, f"{V}/{v}"))["reminders"]
    assert r["title"] == "Onderhoud Golf (115.000 km)" and r["due"] == day(0)
    assert await H.run_round(settings) == 1

    # Done: a service in the log, and the next one 15,000 km further
    r = await client.post(f"/api/v1/thuis/herinneringen/{r['id']}/gedaan", json={}, headers=headers)
    assert r.status_code == 200, r.text
    one = await get(client, headers, f"{V}/{v}")
    assert one["summary"]["service_km"] == 130_100 and one["summary"]["service_left"] == 15_000
    assert one["reminders"][0]["due"] > day(100)


async def test_charging(client, admin, rt):
    headers, _ = admin
    v = await car(client, headers, brandstof="elektrisch")
    await log(client, headers, v, "laad", day(-20), km=1000, kwh=50, prijs=15)
    await log(client, headers, v, "laad", day(-10), km=1200, kwh=20, prijs=6, peil=False)
    await log(client, headers, v, "laad", day(-5), km=1400, kwh=52, prijs=18)
    # What LubeLogger calls a fuel-up of an electric vehicle is kWh as well
    await log(client, headers, v, "tank", day(-1), km=1800, liters=64, prijs=20)
    s = (await get(client, headers, f"{V}/{v}"))["summary"]
    assert s["kwh_last"] == 16.0 and s["kwh_avg"] == 17.0 and s["usage_avg"] is None
    assert s["energy_cost"] == 59 and s["fuel_cost"] == 0 and s["total_cost"] == 59
    st = await get(client, headers, f"{V}/{v}/statistiek")
    assert sum(y["kwh"] for y in st["years"]) == 186


async def test_planning_and_parts(client, admin, settings, rt):
    headers, _ = admin
    v = await car(client, headers)
    await log(client, headers, v, "km", day(-100), km=10_000)
    await log(client, headers, v, "km", day(0), km=15_000)
    bad = await client.post(f"{PLAN}/klussen", json={"title": "x"}, headers=headers)
    assert bad.status_code == 422
    data = {"voertuig": v, "soort": "herstelling", "km": 16_000, "kost": 80}
    r = await client.post(
        f"{PLAN}/klussen", json={"title": "Remblokken", "data": data}, headers=headers
    )
    assert r.status_code == 201, r.text
    task = r.json()
    assert task["data"]["status"] == "gepland" and task["vehicle"] == "Golf"
    [rem] = (await get(client, headers, "/api/v1/thuis/herinneringen"))["items"]
    assert rem["title"] == "Remblokken: Golf (± 16.000 km)" and rem["due"] == day(20)
    # A date before that wins
    url = f"{PLAN}/klussen/{task['id']}"
    r = await client.patch(
        url, json={"data": {"datum": day(3), "status": "bezig"}}, headers=headers
    )
    assert r.status_code == 200 and r.json()["data"]["status"] == "bezig"
    assert (
        await client.patch(url, json={"data": {"status": "weg"}}, headers=headers)
    ).status_code == 422
    assert await H.run_round(settings) == 1
    async with maker(settings)() as session:
        [n] = (await session.scalars(select(Notification))).all()
        assert n.link == "/thuis/voertuigen/planning"

    r = await client.post(f"{url}/klaar", json={"km": 15_000}, headers=headers)
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["kind"] == "herstelling" and done["data"]["kost"] == 80
    assert done["data"]["omschrijving"] == "Remblokken"
    assert (await get(client, headers, f"{PLAN}/klussen"))["items"] == []
    assert (await get(client, headers, "/api/v1/thuis/herinneringen"))["items"] == []
    assert (await client.post(f"{url}/klaar", json={}, headers=headers)).status_code == 404

    r = await client.post(
        f"{PLAN}/onderdelen",
        json={"title": "Blokken", "data": {"aantal": 5, "prijs": "12,50", "minimum": 2}},
        headers=headers,
    )
    part = r.json()
    use = f"{PLAN}/onderdelen/{part['id']}/gebruik"
    r = await client.post(use, json={"aantal": 4, "log_id": done["id"]}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["part"]["data"]["aantal"] == 1
    assert r.json()["log"]["data"]["kost"] == 130
    assert r.json()["log"]["data"]["onderdelen"] == "4× Blokken"
    r = await client.post(use, json={"aantal": 2, "log_id": done["id"]}, headers=headers)
    assert r.status_code == 422

    # The vehicle takes its planning along, not the stock
    await client.patch(
        f"{PLAN}/onderdelen/{part['id']}", json={"data": {"voertuig": v}}, headers=headers
    )
    await client.post(
        f"{PLAN}/klussen", json={"title": "Wassen", "data": {"voertuig": v}}, headers=headers
    )
    assert (await client.delete(f"{V}/{v}", headers=headers)).status_code == 204
    async with maker(settings)() as session:
        [left] = (await session.scalars(select(HomeItem))).all()
        assert left.kind == "vehicle_part" and "voertuig" not in left.data


async def test_attachments_and_csv(client, admin, rt):
    headers, _ = admin
    v = await car(client, headers)
    x = await log(client, headers, v, "onderhoud", day(-1), omschrijving="=1+1", km=1, kost=2)
    folder = (await client.post(f"{V}/{v}/map", headers=headers)).json()["folder_id"]
    up = await client.put(
        f"/api/v1/files/{folder}/upload?name=factuur.pdf", content=b"pdf", headers=headers
    )
    assert up.status_code in (200, 201), up.text
    [f] = (await get(client, headers, f"{V}/{v}"))["files"]
    url = f"{V}/{v}/log/{x['id']}"
    r = await client.put(f"{url}/bestanden", json={"ids": [f["id"]]}, headers=headers)
    assert r.status_code == 200 and r.json()["data"]["bestanden"] == [f["id"]]
    # Only files of this vehicle, and not through the ordinary fields
    r = await client.put(f"{url}/bestanden", json={"ids": [folder]}, headers=headers)
    assert r.status_code == 422
    r = await client.patch(url, json={"data": {"bestanden": [folder], "kost": 3}}, headers=headers)
    assert r.json()["data"]["bestanden"] == [f["id"]] and r.json()["data"]["kost"] == 3

    text = (await client.get(f"{V}/{v}/log.csv", headers=headers)).text
    assert text.splitlines()[0].lstrip("\ufeff").startswith("datum;soort;km;omschrijving")
    assert "'=1+1" in text


async def test_sharing(client, admin, settings, rt):
    headers, _ = admin
    sam = await new_user(client, headers, "sam@example.com")
    kim = await new_user(client, headers, "kim@example.com")
    sam_id, kim_id = await user_id(client, sam), await user_id(client, kim)
    v = await car(client, headers, keuring_tot=day(10))
    assert (await client.get(f"{V}/{v}", headers=sam)).status_code == 404

    url = f"{V}/{v}/delen"
    r = await client.post(url, json={"user_id": sam_id, "permission": "write"}, headers=headers)
    assert r.status_code == 200, r.text
    r = await client.post(url, json={"user_id": kim_id, "notify": False}, headers=headers)
    assert [(s["name"], s["permission"]) for s in r.json()["items"]] == [
        ("sam", "write"),
        ("kim", "read"),
    ]
    me = await user_id(client, headers)
    assert (await client.post(url, json={"user_id": me}, headers=headers)).status_code == 422

    # Both see it, only sam may change it, and only the owner archives, deletes or shares
    for who, write in ((sam, True), (kim, False)):
        [i] = (await get(client, who, V))["items"]
        assert i["shared"]["write"] is write and i["shared"]["owner"]
        body = {"kind": "km", "data": {"km": 500}}
        r = await client.post(f"{V}/{v}/log", json=body, headers=who)
        assert r.status_code == (201 if write else 403)
        r = await client.patch(f"{V}/{v}", json={"archived": True}, headers=who)
        assert r.status_code == 403
        assert (await client.delete(f"{V}/{v}", headers=who)).status_code == 403
        assert (await client.get(url, headers=who)).status_code == 403
        r = await client.post(
            f"{PLAN}/klussen", json={"title": "Klus", "data": {"voertuig": v}}, headers=who
        )
        assert r.status_code == (201 if write else 403)
        assert len((await get(client, who, f"{PLAN}/klussen"))["items"]) == 1
        assert (await get(client, who, "/api/v1/thuis"))["counts"]["vehicle"] == 1
        folder = (await get(client, who, f"{V}/{v}"))["folder_id"]
        r = await client.put(f"/api/v1/files/{folder}/upload?name=a.txt", content=b"x", headers=who)
        assert (r.status_code < 300) is write
    assert (await get(client, headers, f"{V}/{v}"))["shared"] is None

    # Loose stock of the owner stays private; that of the vehicle does not
    for data in ({}, {"voertuig": v}):
        body = {"title": "Filter", "data": {"aantal": 1, **data}}
        await client.post(f"{PLAN}/onderdelen", json=body, headers=headers)
    assert len((await get(client, headers, f"{PLAN}/onderdelen"))["items"]) == 2
    [part] = (await get(client, sam, f"{PLAN}/onderdelen"))["items"]
    loose = {"data": {"voertuig": None}}
    r = await client.patch(f"{PLAN}/onderdelen/{part['id']}", json=loose, headers=sam)
    assert r.status_code == 403

    # The reminder goes to the owner and sam; kim did not want them
    assert await H.run_round(settings) == 1
    async with maker(settings)() as session:
        told = await session.scalars(
            select(Notification.user_id).where(Notification.kind == "thuis")
        )
        assert {str(u) for u in told} == {me, sam_id}
    [rem] = [
        x
        for x in (await get(client, kim, "/api/v1/thuis/herinneringen"))["items"]
        if x["key"] == "keuring"
    ]
    later = f"/api/v1/thuis/herinneringen/{rem['id']}/uitstellen"
    assert (await client.post(later, json={"days": 1}, headers=kim)).status_code == 403
    assert (await client.post(later, json={"days": 1}, headers=sam)).status_code == 200

    # A changed right changes the folder too; stopping takes both away
    await client.post(url, json={"user_id": sam_id, "permission": "read"}, headers=headers)
    async with maker(settings)() as session:
        rows = (await session.scalars(select(Share))).all()
        assert len(rows) == 2 and {s.permission for s in rows} == {"read"}
    items = (await get(client, headers, url))["items"]
    r = await client.delete(f"{url}/{items[0]['id']}", headers=headers)
    assert r.status_code == 204
    assert (await client.get(f"{V}/{v}", headers=sam)).status_code == 404
    assert (await get(client, sam, f"{PLAN}/klussen"))["items"] == []
    assert (await client.delete(f"{V}/{v}", headers=headers)).status_code == 204
    async with maker(settings)() as session:
        for table in (HomeShare, Share, HomeLog):
            assert (await session.scalars(select(table))).all() == []


async def test_share_plant_with_group(client, admin, settings, rt):
    headers, _ = admin
    sam = await new_user(client, headers, "sam@example.com")
    r = await client.post("/api/v1/groups", json={"name": "Huis"}, headers=headers)
    assert r.status_code == 201, r.text
    group = r.json()["id"]
    body = {"title": "Ficus", "data": {"water_dagen": 7}}
    plant = (await client.post(P, json=body, headers=headers)).json()["id"]
    r = await client.post(
        f"{P}/{plant}/delen", json={"group_id": group, "permission": "write"}, headers=headers
    )
    assert r.status_code == 200, r.text
    assert (await get(client, sam, P))["items"] == []
    members = {"user_ids": [await user_id(client, sam)]}
    r = await client.put(f"/api/v1/groups/{group}/members", json=members, headers=headers)
    assert r.status_code < 300, r.text
    assert [i["title"] for i in (await get(client, sam, P))["items"]] == ["Ficus"]
    r = await client.post(f"{P}/water", json={"ids": [plant]}, headers=sam)
    assert r.json() == {"done": 1}
    [x] = (await get(client, headers, f"{P}/dagboek"))["items"]
    assert x["kind"] == "water"
