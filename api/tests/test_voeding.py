"""Plugin voeding (Jonas 13-12, het voedingsdeel van wger): voedingsmiddelen, Open Food Facts
(nep), plannen, dagboek, overzicht en overnemen uit wger (nep); migratie gelijk aan het model."""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from app.db import get_engine
from app.main import app
from app.models import Base
from app.plugins import catalog, runtime
from app.voeding import goals, off
from app.workouts import wger

pytestmark = pytest.mark.anyio
API = "/api/v1/voeding"


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


def test_manifest():
    p = catalog.by_id()["voeding"]
    assert p.builtin and p.old_default_on and p.migrations == ("0064", "0085", "0086")
    assert p.routers == ("app.routers.voeding:router",)


def test_off_product():
    p = off.product(
        {
            "code": "5410000000001",
            "product_name_nl": "Volkorenbrood",
            "brands": "Bakker, Andere",
            "serving_quantity": 35,
            "serving_size": "1 snee (35 g)",
            "nutriments": {"energy_100g": 1046, "proteins_100g": 9, "fat_100g": "2.5"},
        }
    )
    assert p is not None
    assert (p["name"], p["brand"], p["kcal"], p["fat"]) == ("Volkorenbrood", "Bakker", 250, 2.5)
    assert p["unit_g"] == 35 and p["unit_name"] == "1 snee (35 g)"
    assert off.product({"product_name": "x", "nutriments": {}}) is None


async def test_migratie_gelijk_aan_het_model(settings):
    def diff(connection):
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": False}
        )
        return compare_metadata(context, Base.metadata)

    async with get_engine(settings).connect() as conn:
        changes = await conn.run_sync(diff)
    assert [c for c in changes if "food_" in repr(c)] == []


def _off_fake() -> httpx.MockTransport:
    prod = {
        "code": "8710000000002",
        "product_name": "Halfvolle melk",
        "nutriments": {"energy-kcal_100g": 46, "proteins_100g": 3.4, "carbohydrates_100g": 4.8,
                       "fat_100g": 1.5},
    }  # fmt: skip

    def handler(request: httpx.Request) -> httpx.Response:
        assert "PlatformVoeding" in request.headers["User-Agent"]
        if request.url.path == "/cgi/search.pl":
            return httpx.Response(200, json={"products": [prod, {"product_name": "leeg"}]})
        if request.url.path == "/api/v2/product/8710000000002.json":
            return httpx.Response(200, json={"product": prod, "status": 1})
        return httpx.Response(404, json={"status": 0})

    return httpx.MockTransport(handler)


async def test_middelen_plan_dagboek(client, admin, rt, monkeypatch):
    headers, _ = admin
    monkeypatch.setattr(off, "transport", _off_fake)
    r = await client.get(f"{API}/zoeken?q=melk", headers=headers)
    assert r.status_code == 200 and [x["name"] for x in r.json()] == ["Halfvolle melk"]
    r = await client.get(f"{API}/barcode/8710000000002", headers=headers)
    assert r.status_code == 200 and r.json()["source"] == "off"
    melk = r.json()
    # Tweede keer: uit de eigen lijst, niet dubbel
    r = await client.get(f"{API}/barcode/8710000000002", headers=headers)
    assert r.json()["id"] == melk["id"]
    r = await client.get(f"{API}/barcode/1234567", headers=headers)
    assert r.status_code == 404

    r = await client.post(
        f"{API}/items",
        json={"name": "Havermout", "kcal": 370, "protein": 13, "carbs": 59, "fat": 7,
              "unit_name": "kom", "unit_g": 50},
        headers=headers,
    )  # fmt: skip
    assert r.status_code == 201
    haver = r.json()
    r = await client.patch(f"{API}/items/{haver['id']}", json={"favorite": True}, headers=headers)
    assert r.json()["favorite"] is True
    lst = (await client.get(f"{API}/items?q=haver", headers=headers)).json()
    assert [x["name"] for x in lst] == ["Havermout"]

    r = await client.post(
        f"{API}/plans",
        json={
            "name": "Bulk",
            "goal_kcal": 2800,
            "goal_protein": 160,
            "start": "2026-12-01",
            "meals": [
                {
                    "name": "Ontbijt",
                    "time": "07:30",
                    "items": [
                        {"item_id": haver["id"], "grams": 80},
                        {"item_id": melk["id"], "grams": 250},
                    ],
                }
            ],
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    plan = r.json()
    assert plan["meals"][0]["totals"]["kcal"] == pytest.approx(296 + 115)

    # Het ontbijt in het dagboek in één keer, plus een losse regel
    r = await client.post(
        f"{API}/dagboek/maaltijd",
        json={"day": "2026-12-10", "meal_id": plan["meals"][0]["id"]},
        headers=headers,
    )
    assert r.status_code == 201 and len(r.json()) == 2 and r.json()[0]["time"] == "07:30"
    r = await client.post(
        f"{API}/dagboek",
        json={"day": "2026-12-10", "time": "16:00", "item_id": haver["id"], "grams": 50},
        headers=headers,
    )
    assert r.status_code == 201
    extra = r.json()["id"]
    d = (await client.get(f"{API}/dagboek?day=2026-12-10", headers=headers)).json()
    assert len(d["entries"]) == 3 and d["goals"]["kcal"] == 2800
    assert d["totals"]["kcal"] == pytest.approx(296 + 115 + 185)
    assert d["plan"]["name"] == "Bulk"
    d0 = (await client.get(f"{API}/dagboek?day=2026-11-10", headers=headers)).json()
    assert d0["entries"] == [] and d0["goals"] is None  # vóór de start van het plan
    r = await client.patch(f"{API}/dagboek/{extra}", json={"grams": 100}, headers=headers)
    assert r.json()["totals"]["kcal"] == 370

    # In gebruik: niet zomaar weg
    r = await client.delete(f"{API}/items/{haver['id']}", headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "voeding_in_use"
    r = await client.delete(f"{API}/dagboek/{extra}", headers=headers)
    assert r.status_code == 204
    ov = (await client.get(f"{API}/overzicht?days=366", headers=headers)).json()
    assert ov["days"][0]["day"] == "2026-12-10" and ov["days"][0]["kcal"] == pytest.approx(411)
    r = await client.delete(f"{API}/plans/{plan['id']}", headers=headers)
    assert r.status_code == 204
    r = await client.delete(f"{API}/items/{haver['id']}?force=true", headers=headers)
    assert r.status_code == 204


def _wger_fake() -> httpx.MockTransport:
    def page(rows):
        return {"count": len(rows), "next": None, "results": rows}

    data = {
        "/api/v2/nutritionplan/": page(
            [{"id": 4, "description": "Cut", "goal_energy": 2200, "goal_protein": "150",
              "only_logging": False, "creation_date": "2026-11-01"}]
        ),
        "/api/v2/meal/": page([{"id": 9, "plan": 4, "order": 1, "time": "08:00:00", "name": ""}]),
        "/api/v2/mealitem/": page(
            [{"id": 1, "meal": 9, "ingredient": 55, "amount": "2", "weight_unit": 3}]
        ),
        "/api/v2/nutritiondiary/": page(
            [
                {"id": 70, "plan": 4, "meal": 9, "ingredient": 55, "amount": "60",
                 "weight_unit": None, "datetime": "2026-11-03T08:10:00+01:00", "comment": "ok"},
                {"id": 71, "plan": 4, "ingredient": 404, "amount": "10",
                 "datetime": "2026-11-03T12:00:00+01:00"},
            ]
        ),
        "/api/v2/ingredient/55/": {
            "id": 55, "name": "Eieren", "energy": 143, "protein": "12.6", "carbohydrates": "0.7",
            "fat": "9.5", "sodium": "0.14", "code": "",
        },
        "/api/v2/ingredientweightunit/3/": {"id": 3, "gram": 60, "amount": "1.0"},
    }  # fmt: skip

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Token geheim"
        if request.url.path not in data:
            return httpx.Response(404, json={"detail": "Not found."})
        return httpx.Response(200, content=json.dumps(data[request.url.path]))

    return httpx.MockTransport(handler)


async def test_overnemen_uit_wger(client, admin, rt, monkeypatch):
    headers, _ = admin
    monkeypatch.setattr(wger, "transport", _wger_fake)
    body = {"url": "https://wger.example.be", "key": "geheim"}
    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["plans"], out["meals"], out["items"], out["log"], out["skipped"]) == (1, 1, 1, 1, 1)
    assert out["source"] == {"plans": 1, "meals": 1, "log": 2}
    plans = (await client.get(f"{API}/plans", headers=headers)).json()
    assert plans[0]["name"] == "Cut" and plans[0]["goals"]["kcal"] == 2200
    meal = plans[0]["meals"][0]
    assert meal["name"] == "08:00" and meal["items"][0]["grams"] == 120  # 2 x 60 g
    assert meal["items"][0]["item"]["salt"] == pytest.approx(0.35)
    d = (await client.get(f"{API}/dagboek?day=2026-11-03", headers=headers)).json()
    assert [(e["time"], e["grams"], e["note"]) for e in d["entries"]] == [("08:10", 60, "ok")]
    # Opnieuw: niets dubbel
    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    assert r.json()["items"] == 0
    d = (await client.get(f"{API}/dagboek?day=2026-11-03", headers=headers)).json()
    assert len(d["entries"]) == 1
    assert len((await client.get(f"{API}/plans", headers=headers)).json()) == 1
    assert date.fromisoformat(plans[0]["start"]) == date(2026, 11, 1)


def _uid(n: int) -> str:
    """An id as wger 2.6 and later gives it for plans, meals, meal items and diary lines."""
    return f"0193a0b0-0000-7000-8000-{n:012x}"


def _wger_26() -> httpx.MockTransport:
    def page(rows):
        return {"count": len(rows), "next": None, "results": rows}

    plan, late, early, untimed = _uid(4), _uid(8), _uid(9), _uid(10)
    data = {
        "/api/v2/nutritionplan/": page(
            [{"id": plan, "description": "Cut", "goal_energy": 2200, "only_logging": False,
              "creation_date": "2026-11-01"}]
        ),
        # Made in this order; wger shows them by time, one without a time last
        "/api/v2/meal/": page(
            [
                {"id": late, "plan": plan, "order": 1, "time": "19:00:00", "name": "Avond"},
                {"id": untimed, "plan": plan, "order": 1, "time": None, "name": "Tussendoor"},
                {"id": early, "plan": plan, "order": 1, "time": "07:30:00", "name": "Ontbijt"},
            ]
        ),
        "/api/v2/mealitem/": page(
            [
                {"id": _uid(20), "meal": early, "ingredient": 55, "amount": "2", "weight_unit": 3},
                {"id": _uid(21), "meal": late, "ingredient": 55, "amount": "100",
                 "weight_unit": None},
            ]
        ),
        "/api/v2/nutritiondiary/": page(
            [
                {"id": _uid(70), "plan": plan, "meal": early, "ingredient": 55, "amount": "60",
                 "weight_unit": None, "datetime": "2026-11-03T08:10:00+01:00", "comment": "ok"},
                {"id": _uid(71), "plan": plan, "meal": None, "ingredient": 55, "amount": "1",
                 "weight_unit": 3, "datetime": "2026-11-03T23:30:00+01:00", "comment": None},
            ]
        ),
        "/api/v2/ingredient/55/": {
            "id": 55, "name": "Eieren", "energy": 143, "protein": "12.6", "carbohydrates": "0.7",
            "fat": "9.5", "sodium": "0.14", "code": "",
        },
        "/api/v2/ingredientweightunit/3/": {"id": 3, "gram": 60, "amount": "1.0"},
    }  # fmt: skip

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path not in data:
            return httpx.Response(404, json={"detail": "Not found."})
        return httpx.Response(200, content=json.dumps(data[request.url.path]))

    return httpx.MockTransport(handler)


async def test_import_from_wger_2_6(client, admin, rt, monkeypatch):
    """wger 2.6 and later: plans, meals, meal items and diary lines have a UUID. Everything
    comes along, the meals in the order wger shows them, and nothing twice."""
    headers, _ = admin
    monkeypatch.setattr(wger, "transport", _wger_26)
    body = {"url": "https://wger.example.be", "key": "geheim"}
    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["source"] == {"plans": 1, "meals": 3, "log": 2}
    assert (out["plans"], out["meals"], out["items"], out["log"], out["skipped"]) == (1, 3, 1, 2, 0)
    plans = (await client.get(f"{API}/plans", headers=headers)).json()
    assert len(plans) == 1 and plans[0]["name"] == "Cut" and plans[0]["goals"]["kcal"] == 2200
    meals = plans[0]["meals"]
    assert [(m["name"], m["time"]) for m in meals] == [
        ("Ontbijt", "07:30"), ("Avond", "19:00"), ("Tussendoor", "")
    ]  # fmt: skip
    assert [[i["grams"] for i in m["items"]] for m in meals] == [[120], [100], []]
    d = (await client.get(f"{API}/dagboek?day=2026-11-03", headers=headers)).json()
    assert [(e["time"], e["meal"], e["grams"], e["note"]) for e in d["entries"]] == [
        ("08:10", "Ontbijt", 60, "ok"), ("23:30", "", 60, "")
    ]  # fmt: skip

    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    assert r.json()["items"] == 0 and r.json()["log"] == 2
    d = (await client.get(f"{API}/dagboek?day=2026-11-03", headers=headers)).json()
    assert len(d["entries"]) == 2
    plans = (await client.get(f"{API}/plans", headers=headers)).json()
    assert len(plans) == 1 and len(plans[0]["meals"]) == 3


def _wger_data(uuids: bool) -> dict:
    """One wger before (numbers) and after (UUIDs) its upgrade to 2.6, with an ingredient that
    has a Nutri-Score and is vegan."""

    def n(value: int):
        return _uid(value) if uuids else value

    return {
        "/api/v2/nutritionplan/": [
            {"id": n(4), "description": "Cut", "goal_energy": 2200, "goal_protein": 150,
             "only_logging": False, "creation_date": "2026-11-01", "start": "2026-11-02"}
        ],
        "/api/v2/meal/": [{"id": n(9), "plan": n(4), "order": 1, "time": "08:00:00", "name": ""}],
        "/api/v2/mealitem/": [
            {"id": n(1), "meal": n(9), "ingredient": 56, "amount": "40", "weight_unit": None}
        ],
        "/api/v2/nutritiondiary/": [
            {"id": n(70), "plan": n(4), "meal": n(9), "ingredient": 56, "amount": "60",
             "weight_unit": None, "datetime": "2026-11-03T08:10:00+01:00", "comment": "ok"},
            # Twice the same at the same moment: two lines, also after the renumbering
            {"id": n(71), "plan": n(4), "meal": None, "ingredient": 55, "amount": "50",
             "weight_unit": None, "datetime": "2026-11-03T12:00:00+01:00", "comment": None},
            {"id": n(72), "plan": n(4), "meal": None, "ingredient": 55, "amount": "50",
             "weight_unit": None, "datetime": "2026-11-03T12:00:00+01:00", "comment": None},
        ],
        "/api/v2/ingredient/55/": {
            "id": 55, "name": "Eieren", "energy": 143, "protein": "12.6", "carbohydrates": "0.7",
            "fat": "9.5", "sodium": "0.14", "code": "", "is_vegan": False, "is_vegetarian": True,
            "nutriscore": None,
        },
        "/api/v2/ingredient/56/": {
            "id": 56, "name": "Havermout", "energy": 372, "protein": "13.5",
            "carbohydrates": "58.7", "fat": "7", "code": "8710398500434", "is_vegan": True,
            "is_vegetarian": None, "nutriscore": "A",
        },
    }  # fmt: skip


def _wger_of(data: dict) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path not in data:
            return httpx.Response(404, json={"detail": "Not found."})
        found = data[request.url.path]
        if isinstance(found, list):
            found = {"count": len(found), "next": None, "results": found}
        return httpx.Response(200, content=json.dumps(found))

    return httpx.MockTransport(handler)


async def test_import_brings_nutriscore_vegan_and_vegetarian(client, admin, rt, monkeypatch):
    headers, _ = admin
    monkeypatch.setattr(wger, "transport", lambda: _wger_of(_wger_data(False)))
    body = {"url": "https://wger.example.be", "key": "geheim"}
    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    assert r.status_code == 200, r.text
    assert (r.json()["items"], r.json()["log"], r.json()["refreshed"]) == (2, 3, 0)
    items = {i["name"]: i for i in (await client.get(f"{API}/items", headers=headers)).json()}
    oats, eggs = items["Havermout"], items["Eieren"]
    # What is vegan is vegetarian too, also when wger only says the first
    assert (oats["nutriscore"], oats["vegan"], oats["vegetarian"]) == ("a", True, True)
    assert (eggs["nutriscore"], eggs["vegan"], eggs["vegetarian"]) == ("", False, True)
    only = (await client.get(f"{API}/items?vegan=true", headers=headers)).json()
    assert [i["name"] for i in only] == ["Havermout"]
    both = (await client.get(f"{API}/items?vegetarian=true", headers=headers)).json()
    assert sorted(i["name"] for i in both) == ["Eieren", "Havermout"]


async def test_refresh_and_a_renumbered_wger(client, admin, settings, rt, monkeypatch):
    """wger 2.6 gave plans and diary lines a new id: an import from before is recognised (a plan
    by its name and start, a line by its moment, ingredient and amount). `refresh` writes the
    lines again and gives the ingredients of an earlier import what that one did not take."""
    headers, _ = admin
    body = {"url": "https://wger.example.be", "key": "geheim"}
    old = _wger_data(False)
    for key in ("/api/v2/ingredient/55/", "/api/v2/ingredient/56/"):
        for field in ("is_vegan", "is_vegetarian", "nutriscore"):
            del old[key][field]  # as an ingredient of an earlier import: without these
    monkeypatch.setattr(wger, "transport", lambda: _wger_of(old))
    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    assert (r.json()["plans"], r.json()["log"]) == (1, 3)
    plan = (await client.get(f"{API}/plans", headers=headers)).json()[0]
    day = (await client.get(f"{API}/dagboek?day=2026-11-03", headers=headers)).json()["entries"]
    assert len(day) == 3
    # Changed here: the amount of one line
    line = next(e for e in day if e["time"] == "08:10")
    r = await client.patch(f"{API}/dagboek/{line['id']}", json={"grams": 75}, headers=headers)
    assert r.status_code == 200, r.text

    new = _wger_data(True)
    monkeypatch.setattr(wger, "transport", lambda: _wger_of(new))
    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    out = r.json()
    # The changed line no longer looks like the one of wger: it comes next to it
    assert (out["plans"], out["log"], out["items"], out["refreshed"]) == (1, 3, 0, 0)
    plans = (await client.get(f"{API}/plans", headers=headers)).json()
    assert [p["id"] for p in plans] == [plan["id"]]
    again = (await client.get(f"{API}/dagboek?day=2026-11-03", headers=headers)).json()["entries"]
    assert sorted((e["time"], e["grams"]) for e in again) == [
        ("08:10", 60), ("08:10", 75), ("12:00", 50), ("12:00", 50)
    ]  # fmt: skip
    kept = {e["id"] for e in day} & {e["id"] for e in again}
    assert len(kept) == 3  # the two of noon are the lines of before
    items = {i["name"]: i for i in (await client.get(f"{API}/items", headers=headers)).json()}
    assert items["Havermout"]["nutriscore"] == "" and items["Havermout"]["vegan"] is None

    r = await client.post(f"{API}/overnemen/wger", json={**body, "refresh": True}, headers=headers)
    out = r.json()
    assert (out["log"], out["refreshed"], out["items"]) == (3, 3, 0)
    items = {i["name"]: i for i in (await client.get(f"{API}/items", headers=headers)).json()}
    oats = items["Havermout"]
    assert (oats["nutriscore"], oats["vegan"], oats["vegetarian"]) == ("a", True, True)
    assert items["Eieren"]["vegetarian"] is True and items["Eieren"]["vegan"] is False
    final = (await client.get(f"{API}/dagboek?day=2026-11-03", headers=headers)).json()["entries"]
    assert len(final) == 4


async def test_two_plans_with_one_name_after_a_renumbered_wger(client, admin, rt, monkeypatch):
    """Two plans with one name and start stay two after wger gave them new ids."""
    headers, _ = admin
    body = {"url": "https://wger.example.be", "key": "geheim"}

    def data(uuids: bool) -> dict:
        out = _wger_data(uuids)
        twin = {**out["/api/v2/nutritionplan/"][0], "id": _uid(5) if uuids else 5}
        out["/api/v2/nutritionplan/"].append(twin)
        out["/api/v2/meal/"].append(
            {"id": _uid(10) if uuids else 10, "plan": twin["id"], "order": 1, "time": "12:00:00",
             "name": "Middag"}
        )  # fmt: skip
        return out

    monkeypatch.setattr(wger, "transport", lambda: _wger_of(data(False)))
    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    assert r.json()["plans"] == 2, r.text
    before = (await client.get(f"{API}/plans", headers=headers)).json()
    assert sorted(len(p["meals"]) for p in before) == [1, 1]

    monkeypatch.setattr(wger, "transport", lambda: _wger_of(data(True)))
    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    assert r.json()["plans"] == 2, r.text
    after = (await client.get(f"{API}/plans", headers=headers)).json()
    assert sorted(p["id"] for p in after) == sorted(p["id"] for p in before)
    assert sorted(m["name"] for p in after for m in p["meals"]) == ["08:00", "Middag"]


def test_goals_in_percent_and_per_kg():
    assert goals.grams("fat", "pct", 30, 2400, None) == 80.0
    assert goals.grams("protein", "pct", 25, 2400, None) == 150.0
    assert goals.grams("protein", "gkg", 2, None, 81.5) == 163.0
    # Without what it depends on there is nothing to work out
    assert goals.grams("carbs", "pct", 50, None, 80) is None
    assert goals.grams("carbs", "gkg", 4, 2400, None) is None
    assert goals.clean({"protein": {"unit": "gkg", "value": 2}, "fat": {"unit": "pct", "value": 30},
                        "fiber": {"unit": "pct", "value": 5}, "carbs": {"unit": "oz", "value": 1}}
                       ) == {"protein": {"unit": "gkg", "value": 2.0},
                             "fat": {"unit": "pct", "value": 30.0}}  # fmt: skip
    for bad in (
        None,
        [],
        {"protein": 2},
        {"protein": {"unit": "pct", "value": 101}},
        {"protein": {"unit": "gkg", "value": 0}},
        {"fat": {"unit": "pct", "value": True}},
    ):
        assert goals.clean(bad) is None, bad
    saved = {"kcal": 2400, "protein": 150, "carbs": 250, "fat": 70, "fiber": 30}
    units = {"protein": {"unit": "gkg", "value": 2}, "fat": {"unit": "pct", "value": 30}}
    assert goals.resolve(saved, units, 90) == {**saved, "protein": 180.0, "fat": 80.0}
    # Never weighed: the grams saved with the plan stay for that goal
    assert goals.resolve(saved, units, None) == {**saved, "fat": 80.0}
    assert goals.resolve(saved, None, 90) == saved


async def test_goals_follow_the_energy_and_the_body_weight(client, admin, rt):
    headers, _ = admin
    body = {
        "name": "Opbouw",
        "goal_kcal": 2400,
        "goal_protein": 150,
        "goal_carbs": 300,
        "goal_fat": 70,
        "goal_units": {"protein": {"unit": "gkg", "value": 2}, "fat": {"unit": "pct", "value": 30},
                       "carbs": {"unit": "stone", "value": 3}},
    }  # fmt: skip
    r = await client.post(f"{API}/plans", json=body, headers=headers)
    assert r.status_code == 201, r.text
    plan = r.json()
    assert plan["goal_units"] == {
        "protein": {"unit": "gkg", "value": 2.0}, "fat": {"unit": "pct", "value": 30.0}
    }  # fmt: skip
    # Never weighed: the grams that were sent stay for protein; fat follows the energy
    assert (plan["goals"]["protein"], plan["goals"]["fat"], plan["goals"]["carbs"]) == (
        150,
        80,
        300,
    )

    assert (await client.get(f"{API}/gewicht", headers=headers)).json() == {"weight": None}

    r = await client.put(
        "/api/v1/workouts/weight", json={"day": "2026-11-01", "weight": 80}, headers=headers
    )
    assert r.status_code == 200, r.text
    plan = (await client.get(f"{API}/plans", headers=headers)).json()[0]
    assert plan["goals"]["protein"] == 160
    # A later weigh-in on the same day counts, and the diary shows the same goals
    await client.put(
        "/api/v1/workouts/weight",
        json={"day": "2026-11-01", "time": "21:00", "weight": 82},
        headers=headers,
    )
    assert (await client.get(f"{API}/gewicht", headers=headers)).json() == {"weight": 82}
    day = (await client.get(f"{API}/dagboek?day=2026-11-02", headers=headers)).json()
    assert (day["goals"]["protein"], day["goals"]["fat"], day["goals"]["kcal"]) == (164, 80, 2400)
    ov = (await client.get(f"{API}/overzicht?days=7", headers=headers)).json()
    assert ov["goals"]["protein"] == 164

    # Back to plain grams: the units go
    body.update(goal_units=None, goal_protein=140)
    r = await client.put(f"{API}/plans/{plan['id']}", json=body, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["goal_units"] == {} and r.json()["goals"]["protein"] == 140


async def test_copy_of_a_plan(client, admin, rt):
    headers, _ = admin
    item = (
        await client.post(
            f"{API}/items",
            json={"name": "Havermout", "kcal": 370, "protein": 13, "carbs": 59, "fat": 7},
            headers=headers,
        )
    ).json()
    body = {
        "name": "Cut",
        "goal_kcal": 2000,
        "goal_units": {"fat": {"unit": "pct", "value": 25}},
        "start": "2026-11-01",
        "end": "2026-12-31",
        "only_log": True,
        "meals": [
            {"name": "Ontbijt", "time": "07:30", "items": [{"item_id": item["id"], "grams": 80}]},
            {"name": "Avond", "time": "19:00", "items": []},
        ],
    }
    plan = (await client.post(f"{API}/plans", json=body, headers=headers)).json()
    r = await client.post(f"{API}/plans/{plan['id']}/copy", headers=headers)
    assert r.status_code == 201, r.text
    copy = r.json()
    assert copy["id"] != plan["id"] and copy["name"] == "Cut (kopie)"
    # Without dates: a copy is not active by itself next to the original
    assert copy["start"] is None and copy["end"] is None and copy["only_log"] is True
    assert copy["goals"] == plan["goals"] and copy["goal_units"] == plan["goal_units"]
    assert [(m["name"], m["time"], [i["grams"] for i in m["items"]]) for m in copy["meals"]] == [
        ("Ontbijt", "07:30", [80]), ("Avond", "19:00", [])
    ]  # fmt: skip
    assert {m["id"] for m in copy["meals"]}.isdisjoint(m["id"] for m in plan["meals"])
    # The copy stands on its own
    assert (await client.delete(f"{API}/plans/{plan['id']}", headers=headers)).status_code == 204
    left = (await client.get(f"{API}/plans", headers=headers)).json()
    assert [p["name"] for p in left] == ["Cut (kopie)"] and len(left[0]["meals"]) == 2
    r = await client.post(f"{API}/plans/{plan['id']}/copy", headers=headers)
    assert r.status_code == 404


def _off_filters() -> httpx.MockTransport:
    def prod(name: str, grade, tags: list[str]) -> dict:
        return {
            "code": str(abs(hash(name)) % 10**12).rjust(12, "0"),
            "product_name": name,
            "nutriscore_grade": grade,
            "ingredients_analysis_tags": tags,
            "nutriments": {"energy-kcal_100g": 100},
        }

    rows = [
        prod("Tofu", "a", ["en:palm-oil-free", "en:vegan", "en:vegetarian"]),
        prod("Kaas", "d", ["en:non-vegan", "en:vegetarian"]),
        prod("Salami", "e", ["en:non-vegan", "en:non-vegetarian"]),
        prod("Havermelk", "b", ["en:vegan"]),
        prod("Koek", "unknown", ["en:vegan-status-unknown", "en:maybe-vegetarian"]),
        prod("Brood", None, []),
    ]
    sizes: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sizes.append(request.url.params["page_size"])
        assert "nutriscore_grade" in request.url.params["fields"]
        assert "ingredients_analysis_tags" in request.url.params["fields"]
        return httpx.Response(200, json={"products": rows})

    out = httpx.MockTransport(handler)
    out.sizes = sizes  # type: ignore[attr-defined]
    return out


async def test_search_filters_vegan_vegetarian_and_nutriscore(client, admin, rt, monkeypatch):
    headers, _ = admin
    fake = _off_filters()
    monkeypatch.setattr(off, "transport", lambda: fake)

    async def names(query: str) -> list[str]:
        r = await client.get(f"{API}/zoeken?q=eten{query}", headers=headers)
        assert r.status_code == 200, r.text
        return [x["name"] for x in r.json()]

    assert len(await names("")) == 6
    found = {
        x["name"]: x for x in (await client.get(f"{API}/zoeken?q=eten", headers=headers)).json()
    }
    assert (found["Tofu"]["nutriscore"], found["Tofu"]["vegan"], found["Tofu"]["vegetarian"]) == (
        "a", True, True
    )  # fmt: skip
    assert (found["Kaas"]["vegan"], found["Kaas"]["vegetarian"]) == (False, True)
    assert (found["Salami"]["vegan"], found["Salami"]["vegetarian"]) == (False, False)
    # What is vegan is vegetarian too; what is unknown stays unknown
    assert (found["Havermelk"]["vegan"], found["Havermelk"]["vegetarian"]) == (True, True)
    assert (found["Koek"]["nutriscore"], found["Koek"]["vegan"], found["Koek"]["vegetarian"]) == (
        "", None, None
    )  # fmt: skip
    assert await names("&vegan=true") == ["Tofu", "Havermelk"]
    assert await names("&vegetarian=true") == ["Tofu", "Kaas", "Havermelk"]
    assert await names("&nutriscore=b") == ["Tofu", "Havermelk"]  # A or B; unknown does not pass
    assert await names("&nutriscore=d&vegetarian=true") == ["Tofu", "Kaas", "Havermelk"]
    assert await names("&nutriscore=a&vegan=true") == ["Tofu"]
    r = await client.get(f"{API}/zoeken?q=eten&nutriscore=f", headers=headers)
    assert r.status_code == 422
    # With a filter a bigger page is asked, so enough is left after filtering
    assert fake.sizes[0] == str(off.PAGE) and fake.sizes[-2] == str(off.PAGE_FILTERED)

    # The own list: the same filters, and the fields can be set by hand
    for product in (found["Tofu"], found["Kaas"]):
        r = await client.post(f"{API}/items", json=product, headers=headers)
        assert r.status_code == 201, r.text
    r = await client.post(
        f"{API}/items",
        json={"name": "Eigen soep", "kcal": 40, "vegetarian": True, "nutriscore": "c"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    soup = r.json()
    assert (soup["vegan"], soup["vegetarian"], soup["nutriscore"]) == (None, True, "c")

    async def mine(query: str) -> list[str]:
        r = await client.get(f"{API}/items?{query}", headers=headers)
        assert r.status_code == 200, r.text
        return sorted(x["name"] for x in r.json())

    assert await mine("vegan=true") == ["Tofu"]
    assert await mine("vegetarian=true") == ["Eigen soep", "Kaas", "Tofu"]
    assert await mine("nutriscore=c") == ["Eigen soep", "Tofu"]
    assert await mine("nutriscore=c&q=soep") == ["Eigen soep"]
    r = await client.patch(
        f"{API}/items/{soup['id']}", json={"vegan": True, "nutriscore": ""}, headers=headers
    )
    assert r.status_code == 200, r.text
    assert (r.json()["vegan"], r.json()["nutriscore"]) == (True, "")
    assert await mine("vegan=true") == ["Eigen soep", "Tofu"]
    r = await client.post(
        f"{API}/items", json={"name": "x", "kcal": 1, "nutriscore": "z"}, headers=headers
    )
    assert r.status_code == 422


async def test_randwaarden_geven_een_422(client, admin, rt):
    """Bugaudit L5 en L16: een sleutel buiten ASCII en een naam van alleen spaties gaven een 500
    of een plan dat niet meer te bewaren was."""
    headers, _ = admin
    body = {"url": "https://wger.example.be", "key": "géheim"}
    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    assert r.status_code == 422
    r = await client.post(f"{API}/plans", json={"name": "   "}, headers=headers)
    assert r.status_code == 422
