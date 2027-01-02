"""Winkelkaarten (plugin thuis-winkelkaarten; app/thuis/kaarten.py, routers/thuis_winkelkaarten.py,
docs/winkelkaarten.md). Alle nummers zijn verzonnen."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app import backup
from app.main import app
from app.models import HomeItem, HomeShare, Node, Setting, Share
from app.plugins import catalog, runtime
from app.thuis import herinneringen as H
from app.thuis import kaarten
from tests.factories import PASSWORD, code_of, create_user, maker

pytestmark = pytest.mark.anyio
API = "/api/v1/thuis/winkelkaarten"
# Dezelfde gevallen als de web-app en de Android-app
CASES = json.loads(
    (Path(__file__).resolve().parents[2] / "web/src/winkelkaarten/codes.fixture.json").read_text()
)
EAN = next(c["ok"] for c in CASES if c["code"] == "ean13" and "ok" in c)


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


async def person(client, settings, email: str) -> tuple[dict[str, str], str]:
    async with maker(settings)() as session:
        u = await create_user(session, email, display_name=email.split("@")[0].capitalize())
        await session.commit()
        uid = str(u.id)
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}, uid


async def add(client, headers, title="Testwinkel", **data) -> dict:
    body = {"title": title, "data": {"nummer": EAN, "codetype": "ean13", **data}}
    r = await client.post(API, json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


async def cards(client, headers) -> dict[str, dict]:
    r = await client.get(API, headers=headers)
    assert r.status_code == 200, r.text
    return {x["title"]: x for x in r.json()["items"]}


async def sync(client, headers, *changes) -> dict:
    r = await client.post(f"{API}/sync", json={"changes": changes}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_manifest():
    p = catalog.by_id()["thuis-winkelkaarten"]
    assert p.builtin and p.requires == ("thuis",) and not p.default_on


@pytest.mark.parametrize("case", CASES, ids=range(len(CASES)))
def test_nummer_past_in_het_codetype(case):
    if "ok" in case:
        assert kaarten.normal(case["code"], case["number"]) == case["ok"]
    else:
        with pytest.raises(ValueError, match=f"^{case['error']}$"):
            kaarten.normal(case["code"], case["number"])


async def test_kaart_bewaren_wijzigen_en_weggooien(client, admin, rt):
    headers, _ = admin
    card = await add(client, headers, kleur="#AA3300", notities="Kassa 2")
    assert card["data"] == {
        "nummer": EAN,
        "codetype": "ean13",
        "kleur": "#aa3300",
        "notities": "Kassa 2",
    }
    bad = EAN[:-1] + str((int(EAN[-1]) + 1) % 10)
    url = f"{API}/{card['id']}"
    r = await client.patch(url, json={"title": "Anders", "data": {"nummer": bad}}, headers=headers)
    assert r.status_code == 422 and code_of(r) == "kaart_controle"
    # Het type alleen wijzigen kijkt het bestaande nummer na
    r = await client.patch(url, json={"data": {"codetype": "ean8"}}, headers=headers)
    assert code_of(r) == "kaart_lengte"
    assert (await cards(client, headers))["Testwinkel"]["data"]["nummer"] == EAN
    r = await client.patch(
        url, json={"data": {"codetype": "qr", "nummer": " A 1 "}}, headers=headers
    )
    assert r.json()["data"]["nummer"] == " A 1 "  # precies wat in de code staat
    assert (await client.delete(url, headers=headers)).status_code == 204
    assert await cards(client, headers) == {}
    # Zonder codetype of met een onbekend: geen kaart
    r = await client.post(API, json={"title": "X", "data": {"nummer": EAN}}, headers=headers)
    assert r.status_code == 422 and code_of(r) == "kaart_type"


async def test_standaard_alleen_van_jezelf_en_per_kaart_gedeeld(client, admin, settings, rt):
    headers, _ = admin
    ann, ann_id = await person(client, settings, "ann@test.local")
    one, two = await add(client, headers, "Een"), await add(client, headers, "Twee")
    assert await cards(client, ann) == {}
    assert (await client.get(f"{API}/{one['id']}", headers=ann)).status_code == 404

    url = f"{API}/{one['id']}/delen"
    r = await client.post(url, json={"user_id": ann_id, "permission": "read"}, headers=headers)
    assert r.status_code == 200, r.text
    got = await cards(client, ann)
    assert list(got) == ["Een"] and got["Een"]["shared"]["write"] is False
    assert (await cards(client, headers))["Een"]["shared"] is None
    # Delen maakt geen lege map in Bestanden; een kaart met foto deelt haar map wel mee
    async with maker(settings)() as session:
        assert await session.scalar(select(Node.id).where(Node.name == "Winkelkaarten")) is None
    r = await client.post(f"{API}/{one['id']}/map", headers=headers)
    folder = uuid.UUID(r.json()["folder_id"])
    async with maker(settings)() as session:
        assert await session.scalar(select(Share.node_id)) == folder

    # Bekijken is niet wijzigen, weggooien of verder delen
    edit = {"data": {"notities": "x"}}
    r = await client.patch(f"{API}/{one['id']}", json=edit, headers=ann)
    assert r.status_code == 403
    assert (await client.delete(f"{API}/{one['id']}", headers=ann)).status_code == 403
    assert (await client.get(url, headers=ann)).status_code == 403
    await client.post(url, json={"user_id": ann_id, "permission": "write"}, headers=headers)
    r = await client.patch(f"{API}/{one['id']}", json=edit, headers=ann)
    assert r.status_code == 200
    assert (await cards(client, ann))["Een"]["shared"]["write"] is True
    assert (await client.get(f"{API}/{two['id']}", headers=ann)).status_code == 404

    async with maker(settings)() as session:
        share = await session.scalar(select(HomeShare.id))
    assert (await client.delete(f"{url}/{share}", headers=headers)).status_code == 204
    assert await cards(client, ann) == {}


async def test_favoriet_en_laatst_gebruikt_zijn_per_persoon(client, admin, settings, rt):
    headers, _ = admin
    ann, ann_id = await person(client, settings, "ann@test.local")
    card = await add(client, headers)
    share = {"user_id": ann_id, "permission": "read"}
    await client.post(f"{API}/{card['id']}/delen", json=share, headers=headers)
    now = datetime.now(UTC).replace(microsecond=0)
    early, late = now - timedelta(days=2), now - timedelta(hours=1)
    await sync(
        client,
        ann,
        {"id": card["id"], "op": "favorite", "on": True},
        {"id": card["id"], "op": "used", "at": late.isoformat()},
        # Later ontvangen, eerder gebeurd: de klok gaat niet terug
        {"id": card["id"], "op": "used", "at": early.isoformat()},
    )
    mine = (await cards(client, ann))["Testwinkel"]
    assert mine["favorite"] and datetime.fromisoformat(mine["used_at"]) == late
    theirs = (await cards(client, headers))["Testwinkel"]
    assert not theirs["favorite"] and theirs["used_at"] is None
    # Een klok die voorloopt, zet de kaart niet voor altijd bovenaan
    future = (now + timedelta(days=900)).isoformat()
    out = await sync(client, ann, {"id": card["id"], "op": "used", "at": future})
    assert datetime.fromisoformat(out["items"][0]["used_at"]) <= datetime.now(UTC)
    # De kaart weg: niets blijft achter in de eigen rij
    await client.delete(f"{API}/{card['id']}", headers=headers)
    await sync(client, ann, {"id": card["id"], "op": "favorite", "on": True})
    async with maker(settings)() as session:
        row = await session.get(Setting, f"winkelkaarten:{ann_id}")
        assert row.value == {"fav": [], "used": {}, "lists": {}}


async def test_een_toestel_zonder_internet_loopt_bij(client, admin, settings, rt):
    headers, _ = admin
    new = str(uuid.uuid4())
    data = {"nummer": "TEST-0001", "codetype": "code128"}
    first = {"id": new, "op": "new", "title": "Onderweg", "data": data}
    out = await sync(client, headers, first)
    assert out["results"] == [{"id": new, "op": "new", "ok": True, "code": None}]
    assert [x["id"] for x in out["items"]] == [new]
    # Het antwoord kwam niet aan: nog eens sturen maakt geen tweede kaart
    out = await sync(client, headers, first)
    assert len(out["items"]) == 1 and out["results"][0]["ok"]

    # Alleen het gewijzigde veld gaat mee; wat op het web gewijzigd is, blijft
    await client.patch(f"{API}/{new}", json={"data": {"notities": "web"}}, headers=headers)
    out = await sync(
        client, headers, {"id": new, "op": "edit", "data": {"kleur": "#112233"}, "title": None}
    )
    assert out["items"][0]["data"] == {**data, "notities": "web", "kleur": "#112233"}

    # Eén fout houdt de rest niet tegen
    gone = str(uuid.uuid4())
    out = await sync(
        client,
        headers,
        {"id": new, "op": "edit", "data": {"codetype": "itf"}},
        {"id": gone, "op": "edit", "title": "Weg"},
        {"id": gone, "op": "delete"},
        {"id": new, "op": "edit", "title": "Nieuwe naam"},
    )
    assert [x["code"] for x in out["results"]] == ["kaart_cijfers", "not_found", None, None]
    assert out["items"][0]["title"] == "Nieuwe naam"
    assert out["items"][0]["data"]["codetype"] == "code128"
    out = await sync(client, headers, {"id": new, "op": "delete"}, {"id": new, "op": "delete"})
    assert out["items"] == [] and all(x["ok"] for x in out["results"])


async def test_sync_raakt_geen_dingen_van_een_ander(client, admin, settings, rt):
    headers, _ = admin
    ann, ann_id = await person(client, settings, "ann@test.local")
    card = await add(client, headers)
    r = await client.post("/api/v1/thuis/planten", json={"title": "Varen"}, headers=ann)
    plant = r.json()["id"]
    data = {"nummer": "1", "codetype": "qr"}
    out = await sync(
        client,
        ann,
        {"id": card["id"], "op": "new", "title": "Van mij", "data": data},
        {"id": card["id"], "op": "edit", "title": "Van mij"},
        {"id": card["id"], "op": "delete"},
        {"id": card["id"], "op": "favorite"},
        # Een eigen plant is geen kaart
        {"id": plant, "op": "delete"},
    )
    assert [x["code"] for x in out["results"]] == ["not_found"] * 5 and out["items"] == []
    share = {"user_id": ann_id, "permission": "read"}
    await client.post(f"{API}/{card['id']}/delen", json=share, headers=headers)
    out = await sync(
        client,
        ann,
        {"id": card["id"], "op": "edit", "title": "Van mij"},
        {"id": card["id"], "op": "delete"},
    )
    assert [x["code"] for x in out["results"]] == ["thuis_read_only", "not_found"]
    assert list(await cards(client, headers)) == ["Testwinkel"]
    assert (await client.get(f"/api/v1/thuis/planten/{plant}", headers=ann)).status_code == 200


async def test_kaart_bij_een_boodschappenlijst(client, admin, settings, rt):
    headers, _ = admin
    ann, _ = await person(client, settings, "ann@test.local")
    card = await add(client, headers)
    lijst = str(uuid.uuid4())
    url = f"{API}/lijsten/{lijst}"
    r = await client.put(url, json={"card_id": card["id"]}, headers=headers)
    assert r.json() == {"lists": {lijst: card["id"]}}
    assert (await client.get(API, headers=headers)).json()["lists"] == {lijst: card["id"]}
    # Van wie de kaart niet ziet: niet te koppelen, en de koppeling is alleen van jezelf
    r = await client.put(url, json={"card_id": card["id"]}, headers=ann)
    assert r.status_code == 404
    assert (await client.get(API, headers=ann)).json()["lists"] == {}
    r = await client.put(url, json={"card_id": ""}, headers=headers)
    assert r.json() == {"lists": {lijst: ""}}
    r = await client.put(url, json={"card_id": None}, headers=headers)
    assert r.json() == {"lists": {}}


async def test_export_en_terugzetten(client, admin, settings, rt):
    headers, _ = admin
    ann, ann_id = await person(client, settings, "ann@test.local")
    card = await add(client, headers, kleur="#112233")
    await add(client, headers, "QR", codetype="qr", nummer="000123 ")
    await sync(client, headers, {"id": card["id"], "op": "favorite"})
    r = await client.get(f"{API}/export", headers=headers)
    assert "winkelkaarten.json" in r.headers["content-disposition"]
    out = r.json()
    assert [c["title"] for c in out["cards"]] == ["QR", "Testwinkel"]
    assert out["cards"][0]["data"]["nummer"] == "000123 "

    # Wat met je gedeeld is, exporteert de eigenaar
    share = {"user_id": ann_id, "permission": "read"}
    await client.post(f"{API}/{card['id']}/delen", json=share, headers=headers)
    assert (await client.get(f"{API}/export", headers=ann)).json()["cards"] == []

    r = await client.post(f"{API}/import", json=out, headers=headers)
    assert r.json() == {"added": 0, "skipped": 2, "invalid": 0}
    out["cards"].append({"title": "Stuk", "data": {"nummer": "12", "codetype": "ean13"}})
    for c in await client.get(API, headers=headers), await client.get(API, headers=ann):
        assert c.status_code == 200
    bob, _ = await person(client, settings, "bob@test.local")
    r = await client.post(f"{API}/import", json=out, headers=bob)
    assert r.json() == {"added": 2, "skipped": 0, "invalid": 1}
    got = await cards(client, bob)
    assert got["Testwinkel"]["favorite"] and got["Testwinkel"]["data"]["kleur"] == "#112233"
    assert got["QR"]["data"]["nummer"] == "000123 "
    r = await client.post(f"{API}/import", json={"format": "x", "cards": []}, headers=bob)
    assert r.status_code == 422


async def test_kaarten_zitten_in_de_reservekopie(client, admin, settings, rt, tmp_path):
    if not settings.db_url.startswith("sqlite"):
        pytest.skip("de reservekopie van app.backup is die van SQLite")
    headers, _ = admin
    await add(client, headers)
    copy = backup.copy(Path(settings.db_url.split("///", 1)[1]), tmp_path / "kopie")
    with sqlite3.connect(copy) as conn:
        rows = conn.execute("SELECT title, data FROM home_item WHERE kind = 'card'").fetchall()
    assert [(t, json.loads(d)["nummer"]) for t, d in rows] == [("Testwinkel", EAN)]


async def test_niet_voor_gasten_en_uit_is_weg(client, admin, settings, rt):
    headers, _ = admin
    async with maker(settings)() as session:
        await create_user(session, "gast@test.local", role="guest")
        await session.commit()
    r = await client.post(
        "/api/v1/auth/login", json={"email": "gast@test.local", "password": PASSWORD}
    )
    guest = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await client.get(API, headers=guest)).status_code == 403
    await add(client, headers)
    await client.post("/api/v1/admin/plugins/thuis-winkelkaarten/disable", headers=headers)
    assert (await client.get(API, headers=headers)).status_code == 404
    async with maker(settings)() as session:
        assert await session.scalar(select(HomeItem.title).where(HomeItem.kind == "card"))
