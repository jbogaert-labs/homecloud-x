"""Workouts (plugin workouts, routers/workouts.py, app/workouts): oefeningen, schema's,
trainingen, voortgang, lichaamsgewicht, overnemen uit wger (met een nep-wger); uit = 404."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.main import app
from app.plugins import catalog, runtime
from app.routers import workouts as R
from app.workouts import standard, stats, wger
from tests.factories import PASSWORD, create_user, maker

pytestmark = pytest.mark.anyio
API = "/api/v1/workouts"


def test_manifest():
    p = catalog.by_id()["workouts"]
    assert p.builtin and p.old_default_on
    assert p.migrations == ("0058", "0063", "0085", "0086")
    assert p.tasks == ("app.workouts.reminders:loop",)
    assert p.routers == ("app.routers.workouts:router", "app.routers.workouts_meer:router")


def test_e1rm_en_samenvatting():
    assert stats.e1rm(100, 1) == 100
    assert stats.e1rm(100, 5) == pytest.approx(116.67)
    assert stats.e1rm(100, 15) is None and stats.e1rm(None, 5) is None
    p = stats.summarize([stats.SetRow(10, 60, None, None), stats.SetRow(8, 70, None, None)])
    assert p.best_weight == 70 and p.volume == 1160 and p.max_reps == 10 and p.sets == 2


def test_standaard_vaste_ids():
    names = [s[0] for s in standard.STANDARD]
    assert len(names) == len(set(names))
    assert standard.standard_id("Bankdrukken") == standard.standard_id("Bankdrukken")
    assert {s[2] for s in standard.STANDARD} <= set(standard.CATEGORIES)
    assert {s[3] for s in standard.STANDARD} <= set(standard.EQUIPMENT)


def test_gewicht_csv():
    rows, skipped = R.parse_weight_csv(
        "Date,Weight\n2024-01-02,80.5\n03/01/2024;x\n04-01-2024,79\n"
    )
    assert rows == [(R.date(2024, 1, 2), "", 80.5), (R.date(2024, 1, 4), "", 79.0)]
    assert skipped == 2  # de kopregel en de regel zonder gewicht
    rows, _ = R.parse_weight_csv("datum;gewicht\n05-01-2024;78,4\n")
    assert rows == [(R.date(2024, 1, 5), "", 78.4)]
    # Bugaudit L12: zonder kopregel, met een decimale komma op elke regel
    rows, skipped = R.parse_weight_csv("01-03-2024;82,5\n02-03-2024;82,3\n03-03-2024;5\n")
    assert rows == [(R.date(2024, 3, 1), "", 82.5), (R.date(2024, 3, 2), "", 82.3)]
    assert skipped == 1  # 5 kg is geen lichaamsgewicht
    # A time behind the date is the time of that weigh-in (several a day), in any of the shapes
    # the export of this platform and of wger write
    rows, skipped = R.parse_weight_csv(
        "2024-03-01 07:30;82,5\n2024-03-01T21:05:00+01:00,83.1\n01-03-2024 25:00;82\n"
    )
    assert rows == [
        (R.date(2024, 3, 1), "07:30", 82.5),
        (R.date(2024, 3, 1), "21:05", 83.1),
        (R.date(2024, 3, 1), "", 82.0),  # 25:00 is no time
    ]
    assert skipped == 0


def test_wger_eenheden():
    assert wger.kg(100, 2, False) == pytest.approx(45.36)
    assert wger.kg(50, 1, False) == 50 and wger.kg(50, 3, False) is None
    assert wger.reps_of(10, 1) == (10, None, None)
    assert wger.reps_of(30, 3) == (None, 30, None)
    assert wger.reps_of(2, 6) == (None, None, 2000)
    assert wger.first_value([{"iteration": 2, "value": "9"}, {"iteration": 1, "value": "8"}]) == 8
    assert wger.check_base("https://wger.example.be/api/v2/") == "https://wger.example.be"
    with pytest.raises(wger.WgerError):
        wger.check_base("ftp://x")


def test_wger_ids_units_and_names():
    """An id of wger as text, the units of wger 2.5 and later, and names that only differ in
    their plural or punctuation."""
    assert wger.ref(12) == "12"
    assert (
        wger.ref("01a2bcd0-27b0-7ba9-b5b4-b0d438f4b4d9") == "01a2bcd0-27b0-7ba9-b5b4-b0d438f4b4d9"
    )
    for no_id in (None, True, "", " 12", "1/../2", "a?b", "x" * 61, 1.5, [1]):
        assert wger.ref(no_id) is None
    assert wger.reps_of(40, 8) == (None, None, 40)  # metres
    assert wger.reps_of(11, 2) == (11, None, None)  # until failure keeps its number
    assert wger.reps_of(9, 7) == (9, None, None)
    assert wger.kind_of(4) == "time" and wger.kind_of(8) == "distance" and wger.kind_of(1) is None
    assert wger.reps_text(8, 12, 1) == "8-12" and wger.reps_text(5, 5, 1) == "5"
    assert wger.reps_text(60, None, 3) == "60 s" and wger.reps_text(2.5, None, 4) == "2.5 min"
    assert wger.reps_text(3, None, 6) == "3 km" and wger.reps_text(400, None, 8) == "400 m"
    assert wger.reps_text(None, None, 2) == "AMRAP" and wger.reps_text(None, None, 1) == ""
    assert wger.loose("Chin-ups") & wger.loose("Chin Up") & wger.loose("Chin-up")
    assert wger.loose("Crunches") & wger.loose("Crunch")
    assert wger.loose("Deadlifts") & wger.loose("Deadlift")
    assert not wger.loose("Squat") & wger.loose("Front squat")
    assert wger.loose("Abs") == {"abs"} and wger.loose("?!") == set()


def test_standard_exercises_differ_in_more_than_their_plural():
    """Otherwise an exercise from wger could land on the wrong standard exercise."""
    seen: dict[str, str] = {}
    for name, name_en, *_ in standard.STANDARD:
        for key in wger.loose(name) | wger.loose(name_en):
            assert seen.setdefault(key, name) == name, (key, name, seen[key])


def test_sets_in_the_order_they_were_done():
    """Numbers as numbers (10 after 9), and the time as a moment, whatever its zone."""
    same = "2026-11-02T00:00:00+01:00"
    rows = [
        {"id": 10, "date": same},
        {"id": 9, "date": same},
        {"id": 11, "date": "2026-11-01T23:00:00+00:00"},
        {"id": 8, "date": "2026-11-02T00:05:00+01:00"},
    ]
    tz = ZoneInfo("Europe/Brussels")
    assert [r["id"] for r in sorted(rows, key=lambda r: wger.log_order(r, tz))] == [9, 10, 11, 8]
    new = [{"id": "0193a0b0-0000-7000-8000-00000000000b", "date": same},
           {"id": "0193a0b0-0000-7000-8000-00000000000a", "date": same}]  # fmt: skip
    assert [r["id"][-1] for r in sorted(new, key=lambda r: wger.log_order(r, tz))] == ["a", "b"]


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def test_schema_training_voortgang(client, admin, rt):
    headers, _ = admin
    ex = (await client.get(f"{API}/exercises", headers=headers)).json()
    assert len(ex) == len(standard.STANDARD)
    bench = next(e for e in ex if e["name"] == "Bankdrukken")
    assert bench["own"] is False
    # Een standaardoefening kan niemand wijzigen
    r = await client.patch(f"{API}/exercises/{bench['id']}", json={"name": "x"}, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "workouts_standard"
    r = await client.post(
        f"{API}/exercises", json={"name": "Sled push", "category": "benen"}, headers=headers
    )
    assert r.status_code == 201 and r.json()["own"]
    sled = r.json()["id"]

    r = await client.post(
        f"{API}/routines",
        json={
            "name": "Push/Pull",
            "items": [
                {"day": "Push", "exercise_id": bench["id"], "sets": 3, "reps": "5", "weight": 80},
                {"day": "Pull", "exercise_id": sled, "sets": 2, "reps": "10-12"},
            ],
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    routine = r.json()
    assert routine["days"] == ["Push", "Pull"] and len(routine["items"]) == 2

    # Starten met dag Push: 3 sets bankdrukken van 5 x 80, nog niet gedaan
    r = await client.post(
        f"{API}/sessions",
        json={"routine_id": routine["id"], "day": "Push", "started_at": "2026-12-01T18:00:00Z"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s1 = r.json()
    assert [(x["reps"], x["weight"], x["done"]) for x in s1["sets"]] == [(5, 80, False)] * 3
    body = {
        "name": "Push",
        "day": "Push",
        "started_at": "2026-12-01T18:00:00Z",
        "ended_at": "2026-12-01T19:00:00Z",
        "impression": 3,
        "sets": [
            {"exercise_id": bench["id"], "reps": 5, "weight": 80},
            {"exercise_id": bench["id"], "reps": 5, "weight": 85},
            {"exercise_id": bench["id"], "reps": 3, "weight": 90, "done": False},
        ],
    }
    r = await client.put(f"{API}/sessions/{s1['id']}", json=body, headers=headers)
    assert r.status_code == 200 and r.json()["impression"] == 3

    # Tweede keer: zonder gewicht in het schema neemt hij dat van vorige keer; hier staat het
    # gewicht in het schema; "previous" toont wat je deed
    r = await client.post(
        f"{API}/sessions",
        json={"routine_id": routine["id"], "day": "Push", "started_at": "2026-12-04T18:00:00Z"},
        headers=headers,
    )
    s2 = r.json()
    assert [(x["reps"], x["weight"]) for x in s2["previous"][bench["id"]]] == [(5, 80), (5, 85)]
    body2 = dict(body, started_at="2026-12-04T18:00:00Z", ended_at=None)
    body2["sets"] = [{"exercise_id": bench["id"], "reps": 3, "weight": 95}]
    await client.put(f"{API}/sessions/{s2['id']}", json=body2, headers=headers)

    last = await client.get(f"{API}/exercises/{bench['id']}/last", headers=headers)
    assert [(x["reps"], x["weight"]) for x in last.json()] == [(3, 95)]
    p = (await client.get(f"{API}/exercises/{bench['id']}/progress", headers=headers)).json()
    assert [x["best_weight"] for x in p["points"]] == [85, 95]
    assert p["records"]["best_weight"]["value"] == 95
    assert p["records"]["volume"]["value"] == 825  # 5x80 + 5x85
    lst = (await client.get(f"{API}/sessions?limit=1", headers=headers)).json()
    assert lst["items"][0]["id"] == s2["id"] and lst["cursor"]
    nxt = await client.get(f"{API}/sessions", params={"before": lst["cursor"]}, headers=headers)
    assert [x["id"] for x in nxt.json()["items"]] == [s1["id"]]
    assert nxt.json()["items"][0]["volume"] == 825 and nxt.json()["items"][0]["sets"] == 2

    # Een eigen oefening in gebruik kan niet weg; een vreemde oefening in een set ook niet
    assert (await client.delete(f"{API}/exercises/{sled}", headers=headers)).status_code == 409
    bad = dict(body, sets=[{"exercise_id": routine["id"], "reps": 1}])
    r = await client.put(f"{API}/sessions/{s1['id']}", json=bad, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "workouts_exercise"
    ov = (await client.get(f"{API}/overview", headers=headers)).json()
    assert ov["total_sessions"] == 2 and ov["routines"] == 1 and len(ov["weeks"]) == 12


async def test_alleen_van_jezelf(client, admin, settings, rt):
    headers, _ = admin
    r = await client.post(f"{API}/sessions", json={}, headers=headers)
    sid = r.json()["id"]
    async with maker(settings)() as session:
        await create_user(session, "lotte@example.com", display_name="Lotte")
        await session.commit()
    r = await client.post(
        "/api/v1/auth/login", json={"email": "lotte@example.com", "password": PASSWORD}
    )
    lotte = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await client.get(f"{API}/sessions/{sid}", headers=lotte)).status_code == 404
    assert (await client.get(f"{API}/sessions", headers=lotte)).json()["items"] == []


async def test_gewicht(client, admin, rt):
    headers, _ = admin
    r = await client.put(
        f"{API}/weight", json={"day": "2026-12-01", "weight": 82.3}, headers=headers
    )
    one = r.json()
    assert uuid.UUID(one.pop("id"))
    assert one == {"day": "2026-12-01", "time": "", "weight": 82.3, "note": ""}
    await client.put(f"{API}/weight", json={"day": "2026-12-01", "weight": 82.0}, headers=headers)
    r = await client.post(
        f"{API}/weight/import", json={"text": "2026-12-01,81.5\n2026-12-02,81"}, headers=headers
    )
    assert r.json() == {"added": 1, "updated": 1, "skipped": 0}
    w = (await client.get(f"{API}/weight", headers=headers)).json()
    assert [(x["day"], x["weight"]) for x in w] == [("2026-12-01", 81.5), ("2026-12-02", 81)]
    assert (await client.delete(f"{API}/weight/2026-12-02", headers=headers)).status_code == 204
    ov = (await client.get(f"{API}/overview", headers=headers)).json()
    assert ov["last_weight"] == {"day": "2026-12-01", "weight": 81.5}


def _jpeg() -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (20, 20), "blue").save(buf, "JPEG")
    return buf.getvalue()


_JPEG = _jpeg()


def _wger_fake(calls: list[str]) -> httpx.MockTransport:
    def page(rows):
        return {"count": len(rows), "next": None, "previous": None, "results": rows}

    data = {
        "/api/v2/version/": "2.4.0",
        "/api/v2/userprofile/": page([{"weight_unit": "kg"}]),
        "/api/v2/language/": page([{"id": 2, "short_name": "en"}, {"id": 6, "short_name": "nl"}]),
        "/api/v2/weightentry/": page(
            [{"id": 1, "date": "2026-11-01", "weight": "80.50"}, {"id": 2, "date": "x"}]
        ),
        "/api/v2/routine/": page([{"id": 7, "name": "5x5", "description": "Sterk"}]),
        "/api/v2/routine/7/structure/": {
            "id": 7,
            "days": [
                {
                    "name": "A",
                    "is_rest": False,
                    "slots": [
                        {
                            "entries": [
                                {
                                    "exercise": 73,
                                    "weight_unit": 1,
                                    "repetition_unit": 1,
                                    "set_nr_configs": [{"iteration": 1, "value": "5"}],
                                    "repetitions_configs": [{"iteration": 1, "value": "5"}],
                                    "weight_configs": [{"iteration": 1, "value": "60.00"}],
                                    "rest_configs": [{"iteration": 1, "value": "180"}],
                                    "rir_configs": [{"iteration": 1, "value": "2"}],
                                }
                            ]
                        },
                        {
                            "entries": [
                                {"exercise": 999, "set_nr_configs": [{"iteration": 1, "value": 3}]},
                                {"exercise": 73, "set_nr_configs": [{"iteration": 1, "value": 3}]},
                            ]
                        },
                    ],
                },
                {"name": "Rust", "is_rest": True, "slots": []},
            ],
        },
        "/api/v2/exerciseinfo/73/": {
            "id": 73,
            "category": {"name": "Chest"},
            "translations": [{"name": "Bench Press", "language": 2}],
        },
        "/api/v2/exerciseinfo/999/": {
            "id": 999,
            "category": {"name": "Legs"},
            "equipment": [{"name": "Barbell"}],
            "muscles": [{"name": "Quadriceps femoris", "name_en": "Quads"}],
            "muscles_secondary": [{"name": "Gluteus maximus", "name_en": "Glutes"}],
            "translations": [
                {"name": "Zercher squat", "language": 2},
                {"name": "Zercher-squat", "language": 6},
            ],
        },
        "/api/v2/workoutsession/": page(
            [
                {
                    "id": "0193-aaaa",
                    "routine": 7,
                    "notes": "Ging goed",
                    "impression": "3",
                    "datetime_start": "2026-11-02T18:00:00+01:00",
                    "datetime_end": "2026-11-02T19:10:00+01:00",
                }
            ]
        ),
        "/api/v2/workoutlog/": page(
            [
                {
                    "id": 1,
                    "session": "0193-aaaa",
                    "exercise": 73,
                    "repetitions": "5",
                    "repetitions_unit": 1,
                    "weight": "135",
                    "weight_unit": 2,
                    "date": "2026-11-02T18:05:00+01:00",
                },
                {
                    "id": 2,
                    "session": None,
                    "exercise": 999,
                    "repetitions": "8",
                    "repetitions_unit": 1,
                    "weight": "70",
                    "weight_unit": 1,
                    "date": "2026-11-05T10:00:00+01:00",
                },
            ]
        ),  # fmt: skip
        "/api/v2/measurement-category/": page([{"id": 3, "name": "Taille", "unit": "cm"}]),
        "/api/v2/measurement/": page(
            [
                {"id": 1, "category": 3, "date": "2026-11-01", "value": "84.5", "notes": ""},
                {"id": 2, "category": 3, "date": "2026-11-08", "value": "84.0", "notes": "ok"},
            ]
        ),
        "/api/v2/gallery/": page(
            [
                {
                    "id": 5,
                    "date": "2026-11-01",
                    "image": "https://wger.example.be/media/gallery/1/voor.jpg",
                    "description": "Start",
                },
                {"id": 6, "date": "2026-11-02", "image": "https://elders.example/x.jpg"},
            ]
        ),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        assert request.headers["Authorization"] == "Token geheim"
        assert parse_qs(request.url.query.decode()).get("offset", ["0"]) == ["0"]
        if request.url.path == "/media/gallery/1/voor.jpg":
            return httpx.Response(200, content=_JPEG)
        if request.url.path not in data:
            return httpx.Response(404, json={"detail": "Not found."})
        return httpx.Response(200, content=json.dumps(data[request.url.path]))

    return httpx.MockTransport(handler)


async def test_overnemen_uit_wger(client, admin, rt, monkeypatch):
    headers, _ = admin
    calls: list[str] = []
    monkeypatch.setattr(wger, "transport", lambda: _wger_fake(calls))
    body = {"url": "https://wger.example.be", "key": "geheim"}
    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["weights"] == 1 and out["routines"] == 1 and out["sessions"] == 2
    assert out["sets"] == 2 and out["exercises"] == 1  # Bench Press = standaard Bankdrukken
    assert out["measures"] == 2 and out["photos"] == 1 and out["skipped"] == 2  # x en elders
    assert out["source"] == {
        "weights": 2, "routines": 1, "sessions": 1, "sets": 2, "measures": 2, "photos": 2
    }  # fmt: skip

    routine = (await client.get(f"{API}/routines", headers=headers)).json()[0]
    assert routine["name"] == "5x5" and routine["days"] == ["A"]
    item = routine["items"][0]
    assert (item["sets"], item["reps"], item["weight"], item["rest_s"]) == (5, "5", 60, 180)
    assert item["rir"] == 2 and item["superset"] == ""
    assert [i["superset"] for i in routine["items"][1:]] == ["A", "A"]
    ex = {e["id"]: e for e in (await client.get(f"{API}/exercises", headers=headers)).json()}
    assert ex[item["exercise_id"]]["name"] == "Bankdrukken"
    zercher = next(e for e in ex.values() if e["own"])
    assert (zercher["name"], zercher["category"], zercher["equipment"]) == (
        "Zercher-squat", "benen", "stang"
    )  # fmt: skip
    assert zercher["muscles"] == ["quadriceps"] and zercher["muscles2"] == ["bilspieren"]
    m = (await client.get(f"{API}/measures", headers=headers)).json()
    assert m[0]["name"] == "Taille" and [v["value"] for v in m[0]["values"]] == [84.5, 84]
    ph = (await client.get(f"{API}/photos", headers=headers)).json()
    assert len(ph) == 1 and ph[0]["note"] == "Start" and ph[0]["day"] == "2026-11-01"

    lst = (await client.get(f"{API}/sessions", headers=headers)).json()["items"]
    assert len(lst) == 2
    s = (await client.get(f"{API}/sessions/{lst[1]['id']}", headers=headers)).json()
    assert s["notes"] == "Ging goed" and s["impression"] == 3 and s["routine_name"] == "5x5"
    assert s["sets"][0]["weight"] == pytest.approx(61.23, abs=0.01)  # 135 lb
    assert (await client.get(f"{API}/weight", headers=headers)).json()[0]["weight"] == 80.5

    # Opnieuw: niets dubbel
    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    assert r.json()["sessions"] == 0 and r.json()["exercises"] == 0
    assert len((await client.get(f"{API}/sessions", headers=headers)).json()["items"]) == 2
    assert len((await client.get(f"{API}/routines", headers=headers)).json()) == 1
    assert (
        r.json()["photos"] == 1
        and len((await client.get(f"{API}/photos", headers=headers)).json()) == 1
    )
    assert len((await client.get(f"{API}/measures", headers=headers)).json()[0]["values"]) == 2


async def test_wger_fouten(client, admin, rt, monkeypatch):
    headers, _ = admin

    def weiger() -> httpx.MockTransport:
        return httpx.MockTransport(lambda req: httpx.Response(401, json={}))

    monkeypatch.setattr(wger, "transport", weiger)
    r = await client.post(
        f"{API}/overnemen/wger",
        json={"url": "https://w.example.be", "key": "zeergeheim"},
        headers=headers,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "workouts_wger"
    assert "zeergeheim" not in r.text


def _uid(n: int) -> str:
    """An id as wger 2.6 and later gives it: a UUID of version 7. Its first 48 bits are the
    millisecond it was made in (here one later per number), the rest is random."""
    return str(
        uuid.UUID(int=((0x0193A0B00000 + n) << 80) | (7 << 76) | (2 << 62) | (n * 7919) % 4093)
    )


def _wger_28(calls: list[str], *, weightentry: bool = True) -> httpx.MockTransport:
    """A wger 2.8: UUIDs for sessions, logs, measurements and their categories; body weight is a
    measurement category that `/weightentry/` serves too (weightentry False: a wger that dropped
    that endpoint); a group of categories and a calculated one; units other than repetitions."""

    def page(rows):
        return {"count": len(rows), "next": None, "previous": None, "results": rows}

    def one(n: int) -> list[dict]:
        return [{"iteration": 1, "value": str(n)}]

    def info(wger_id: int, name: str, category: str) -> dict:
        return {
            "id": wger_id,
            "category": {"name": category},
            "translations": [{"name": name, "language": 2}],
        }

    def cat(n: int, name: str, unit: str, metric: str = "custom", **more) -> dict:
        return {
            "id": _uid(n),
            "name": name,
            "unit": unit,
            "metric_type": metric,
            "parent": None,
            "is_official": False,
            "dynamic_type": "NONE",
            **more,
        }

    def value(n: int, category: int, at: str, v: float, **more) -> dict:
        return {"id": _uid(n), "category": _uid(category), "date": at, "value": v, "notes": "",
                "source": "user", "extra_data": {}, **more}  # fmt: skip

    day = "2026-07-02T00:00:00+02:00"

    def log(n: int, exercise: int, reps, unit: int, weight=None, weight_unit=1, **more) -> dict:
        return {"id": _uid(n), "session": _uid(1), "routine": 7, "exercise": exercise,
                "repetitions": reps, "repetitions_unit": unit, "weight": weight,
                "weight_unit": weight_unit, "rir": None, "rest": None, "notes": None,
                "date": day, **more}  # fmt: skip

    body_weight = [
        value(20, 10, "2026-11-01T21:00:00+01:00", 179.0, extra_data={"unit": "lb"}),
        value(21, 10, "2026-11-01T07:30:00+01:00", 80.5),
    ]
    data = {
        "/api/v2/version/": "2.8.0",
        "/api/v2/userprofile/": page([{"weight_unit": "kg"}]),
        "/api/v2/language/": page([{"id": 2, "short_name": "en"}, {"id": 6, "short_name": "nl"}]),
        # The old endpoint gives every value in the unit of the profile, the oldest first
        "/api/v2/weightentry/": page(
            [
                {"id": _uid(21), "date": "2026-11-01T07:30:00+01:00", "weight": "80.50"},
                {"id": _uid(20), "date": "2026-11-01T21:00:00+01:00", "weight": "81.19"},
            ]
        ),
        "/api/v2/routine/": page([{"id": 7, "name": "Benen en lopen", "description": ""}]),
        "/api/v2/routine/7/structure/": {
            "id": 7,
            "days": [
                {
                    "id": 31,
                    "name": "Benen",
                    "is_rest": False,
                    "slots": [
                        {
                            "entries": [
                                {
                                    "exercise": 615,
                                    "repetition_unit": 1,
                                    "weight_unit": 1,
                                    "set_nr_configs": one(5),
                                    "repetitions_configs": one(5),
                                }
                            ]
                        },
                        {
                            "entries": [
                                {
                                    "exercise": 800,
                                    "repetition_unit": 3,
                                    "set_nr_configs": one(3),
                                    "repetitions_configs": one(60),
                                }
                            ]
                        },
                        {
                            "entries": [
                                {
                                    "exercise": 801,
                                    "repetition_unit": 6,
                                    "weight_unit": 5,
                                    "set_nr_configs": one(1),
                                    "repetitions_configs": one(3),
                                    "weight_configs": one(10),
                                }
                            ]
                        },
                        {
                            "entries": [
                                {"exercise": 802, "repetition_unit": 2, "set_nr_configs": one(2)}
                            ]
                        },
                    ],
                },
                {"id": 32, "name": "Rug", "is_rest": False, "slots": []},
            ],
        },  # fmt: skip
        "/api/v2/exerciseinfo/615/": info(615, "Squats", "Legs"),
        "/api/v2/exerciseinfo/800/": info(800, "Side Plank", "Abs"),
        "/api/v2/exerciseinfo/801/": info(801, "Jogging", "Cardio"),
        "/api/v2/exerciseinfo/802/": info(802, "Chin-ups", "Back"),
        "/api/v2/exerciseinfo/803/": info(803, "Sled push", "Legs"),
        "/api/v2/workoutsession/": page(
            [
                {
                    "id": _uid(1),
                    "routine": 7,
                    "day": 31,
                    "notes": None,
                    "impression": "2",
                    "datetime_start": "2026-07-02T18:00:00+02:00",
                    "datetime_end": "2026-07-02T19:10:00+02:00",
                }
            ]
        ),
        # All at the same moment and not in the order they were made: the id decides
        "/api/v2/workoutlog/": page(
            [
                log(45, 803, "20", 8, "60"),  # 20 m with 60 kg
                log(42, 615, "5", 1, "100", rir="1.5", rest=150, notes="zwaar"),
                log(40, 802, "11", 2, None, 3),  # until failure, body weight
                log(44, 801, "400", 8),  # metres
                log(41, 615, "5", 1, "100", rest=99999),
                log(43, 801, "3", 6, "10", 5),  # km at 10 km/h
            ]
        ),
        "/api/v2/measurement-category/": page(
            [
                cat(10, "Body weight", "kg", "body_weight", is_official=True),
                cat(11, "Taille", "cm"),
                cat(12, "Blood pressure", "mmHg", "blood_pressure"),
                cat(13, "Systolic", "mmHg", "blood_pressure_systolic", parent=_uid(12)),
                cat(14, "BMI", "", dynamic_type="BMI"),
                cat(15, "Kuit", "cm"),
            ]
        ),
        # The newest first, as wger gives them
        "/api/v2/measurement/": page(
            [
                value(33, 13, "2026-11-08T09:00:00+01:00", 121, source="apple"),
                value(32, 11, "2026-11-08T20:00:00+01:00", 85.5),
                value(31, 11, "2026-11-08T07:00:00+01:00", 84.5),
                *body_weight,
                value(30, 11, "2026-11-01T07:00:00+01:00", 86),
            ]
        ),
        "/api/v2/gallery/": page(
            [
                {
                    "id": 5,
                    "date": "2026-11-01",
                    "description": "Start",
                    "image": "https://wger.example.be/media/gallery/1/voor.jpg",
                }
            ]
        ),  # fmt: skip
    }
    if not weightentry:
        del data["/api/v2/weightentry/"]

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/media/gallery/1/voor.jpg":
            return httpx.Response(200, content=_JPEG)
        if request.url.path not in data:
            return httpx.Response(404, json={"detail": "Not found."})
        return httpx.Response(200, content=json.dumps(data[request.url.path]))

    return httpx.MockTransport(handler)


def _moment(text: str) -> datetime:
    """A time of the API as a moment (SQLite gives it back without its zone: that is UTC)."""
    at = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return at if at.tzinfo else at.replace(tzinfo=UTC)


async def test_import_from_wger_2_8(client, admin, rt, monkeypatch):
    """wger 2.6 and later: ids are UUIDs. Body measurements come along, body weight is not
    imported a second time as a measurement, and units other than repetitions are kept."""
    headers, _ = admin
    calls: list[str] = []
    monkeypatch.setattr(wger, "transport", lambda: _wger_28(calls))
    body = {"url": "https://wger.example.be", "key": "geheim"}
    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["source"] == {
        "weights": 2, "routines": 1, "sessions": 1, "sets": 6, "measures": 4, "photos": 1
    }  # fmt: skip
    assert {k: out[k] for k in out["source"]} == out["source"] and out["skipped"] == 0
    assert out["exercises"] == 3  # Side Plank, Jogging and Sled push; the other two are standard

    # Body weight: both weigh-ins of the day, each with its time; not among the measurements
    weight = (await client.get(f"{API}/weight", headers=headers)).json()
    assert [(w["day"], w["time"], w["weight"]) for w in weight] == [
        ("2026-11-01", "07:30", 80.5), ("2026-11-01", "21:00", 81.19)
    ]  # fmt: skip
    kinds = {m["name"]: m for m in (await client.get(f"{API}/measures", headers=headers)).json()}
    assert set(kinds) == {"Taille", "Systolic", "Kuit"}
    assert kinds["Systolic"]["group"] == "Blood pressure" and kinds["Taille"]["group"] == ""
    assert [(v["day"], v["time"], v["value"]) for v in kinds["Taille"]["values"]] == [
        ("2026-11-01", "07:00", 86), ("2026-11-08", "07:00", 84.5), ("2026-11-08", "20:00", 85.5)
    ]  # fmt: skip
    assert [v["value"] for v in kinds["Systolic"]["values"]] == [121]
    assert kinds["Kuit"]["values"] == []

    ex = {e["id"]: e for e in (await client.get(f"{API}/exercises", headers=headers)).json()}
    by_name = {e["name"]: e for e in ex.values()}
    assert not by_name["Squat"]["own"] and "Squats" not in by_name
    assert "Chin-ups" not in by_name
    # What a set of an own exercise shows follows from how it was logged or planned
    assert by_name["Jogging"]["kind"] == "distance" and by_name["Side Plank"]["kind"] == "time"
    assert by_name["Sled push"]["kind"] == "weight"

    routine = (await client.get(f"{API}/routines", headers=headers)).json()[0]
    items = [
        (ex[i["exercise_id"]]["name"], i["sets"], i["reps"], i["weight"], i["weight_unit"])
        for i in routine["items"]
    ]
    assert items == [
        ("Squat", 5, "5", None, ""),
        ("Side Plank", 3, "60 s", None, ""),
        ("Jogging", 1, "3 km", 10, "kmh"),  # a speed keeps its number and its unit
        ("Chin-up", 2, "AMRAP", None, ""),
    ]  # fmt: skip

    lst = (await client.get(f"{API}/sessions", headers=headers)).json()["items"]
    assert len(lst) == 1
    s = (await client.get(f"{API}/sessions/{lst[0]['id']}", headers=headers)).json()
    assert s["routine_name"] == "Benen en lopen" and s["day"] == "Benen" and s["impression"] == 2
    assert _moment(s["started_at"]) == datetime(2026, 7, 2, 16, 0, tzinfo=UTC)
    assert _moment(s["ended_at"]) == datetime(2026, 7, 2, 17, 10, tzinfo=UTC)
    sets = [
        (ex[x["exercise_id"]]["name"], x["reps"], x["weight"], x["distance"], x["rir"], x["rest_s"])
        for x in s["sets"]
    ]
    assert sets == [
        ("Chin-up", 11, None, None, 0, None),
        ("Squat", 5, 100, None, None, None),
        ("Squat", 5, 100, None, 1.5, 150),
        ("Jogging", None, 10, 3000, None, None),
        ("Jogging", None, None, 400, None, None),
        ("Sled push", None, 60, 20, None, None),
    ]
    assert s["sets"][2]["note"] == "zwaar"
    assert [x["weight_unit"] for x in s["sets"]] == ["", "", "", "kmh", "", ""]

    # Again: nothing twice
    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    again = r.json()
    assert again["sessions"] == 0 and again["sets"] == 0 and again["exercises"] == 0
    assert again["measures"] == 4 and again["photos"] == 1 and again["weights"] == 2
    assert len((await client.get(f"{API}/sessions", headers=headers)).json()["items"]) == 1
    after = (await client.get(f"{API}/measures", headers=headers)).json()
    assert sorted((m["name"], len(m["values"])) for m in after) == [
        ("Kuit", 0), ("Systolic", 1), ("Taille", 3)
    ]  # fmt: skip
    assert again["here"] == {"sessions": 1, "sets": 6}
    assert len((await client.get(f"{API}/photos", headers=headers)).json()) == 1
    assert len((await client.get(f"{API}/exercises", headers=headers)).json()) == len(ex)


async def test_import_body_weight_without_the_old_endpoint(client, admin, rt, monkeypatch):
    """A wger without `/weightentry/`: the body-weight category is the body weight then, each
    value in its own unit."""
    headers, _ = admin
    monkeypatch.setattr(wger, "transport", lambda: _wger_28([], weightentry=False))
    body = {"url": "https://wger.example.be", "key": "geheim"}
    out = (await client.post(f"{API}/overnemen/wger", json=body, headers=headers)).json()
    assert out["weights"] == 2 and out["source"]["weights"] == 2 and out["measures"] == 4
    weight = (await client.get(f"{API}/weight", headers=headers)).json()
    assert [(w["day"], w["time"], w["weight"]) for w in weight] == [
        ("2026-11-01", "07:30", 80.5), ("2026-11-01", "21:00", 81.19)  # 179 lb
    ]  # fmt: skip
    names = {m["name"] for m in (await client.get(f"{API}/measures", headers=headers)).json()}
    assert "Body weight" not in names


async def test_uit_is_404(client, admin, rt):
    headers, _ = admin
    r = await client.post("/api/v1/admin/plugins/workouts/disable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False
    assert (await client.get(f"{API}/exercises", headers=headers)).status_code == 404
