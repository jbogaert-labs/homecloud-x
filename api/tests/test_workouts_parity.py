"""Workouts, third round (migration 0086, what wger still had on top): kinds of sets and days,
a weight in plates or as a speed, several weigh-ins and measurements a day, own templates that
can be shared, groups and bars for measurements, and reminders through the notification
centre."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.main import app
from app.models import Notification, Setting
from app.plugins import runtime
from app.workouts import kinds, reminders, standard
from tests.factories import PASSWORD, create_user, maker

pytestmark = pytest.mark.anyio
API = "/api/v1/workouts"


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def _user(client, settings, email: str) -> dict[str, str]:
    async with maker(settings)() as session:
        await create_user(session, email)
        await session.commit()
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_kinds():
    assert kinds.set_type("warmup") == "warmup" and kinds.set_type("x") == ""
    assert kinds.set_type(None) == "" and kinds.weight_unit("plates") == "plates"
    assert kinds.weight_unit("kg") == "" and kinds.weight_unit(5) == ""
    days = {"Push", "Pull"}
    assert kinds.day_types({"Push": "emom", " Pull ": "amrap", "Benen": "hiit", "x": 1}, days) == {
        "Push": "emom",
        "Pull": "amrap",
    }
    assert kinds.day_types({"Push": "custom"}, days) == {} and kinds.day_types(None, days) == {}
    assert kinds.day_types(["Push"], days) == {}


async def test_kinds_of_sets_and_units(client, admin, rt):
    """A warm-up counts for no record, volume or statistic; a weight in plates is no kg. A
    session started from a routine gives every set the kind and unit of its entry, and looks at
    the sets of the same kind of last time."""
    headers, _ = admin
    await client.get(f"{API}/exercises", headers=headers)
    squat = str(standard.standard_id("Squat"))
    press = str(standard.standard_id("Leg press"))
    routine = {
        "name": "Benen",
        "day_types": {"A": "emom", "B": "amrap", "A ": "x"},
        "items": [
            {"day": "A", "exercise_id": squat, "sets": 1, "reps": "10", "weight": 40,
             "set_type": "warmup"},
            {"day": "A", "exercise_id": squat, "sets": 2, "reps": "5", "weight": 100},
            {"day": "A", "exercise_id": press, "sets": 1, "reps": "12", "weight": 7,
             "set_type": "dropset", "weight_unit": "plates"},
            {"day": "A", "exercise_id": press, "sets": 1, "reps": "8", "set_type": "nonsense",
             "weight_unit": "stone"},
        ],
    }  # fmt: skip
    r = await client.post(f"{API}/routines", json=routine, headers=headers)
    assert r.status_code == 201, r.text
    saved = r.json()
    assert saved["day_types"] == {"A": "emom"}  # only days of the routine, only known kinds
    assert [(i["set_type"], i["weight_unit"]) for i in saved["items"]] == [
        ("warmup", ""), ("", ""), ("dropset", "plates"), ("", "")
    ]  # fmt: skip
    assert saved["is_template"] is False and saved["shared"] is False

    start = {"routine_id": saved["id"], "day": "A", "started_at": "2026-11-02T18:00:00Z"}
    r = await client.post(f"{API}/sessions", json=start, headers=headers)
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["day_type"] == "emom"
    assert [(x["set_type"], x["weight_unit"], x["reps"], x["weight"]) for x in s["sets"]] == [
        ("warmup", "", 10, 40), ("", "", 5, 100), ("", "", 5, 100),
        ("dropset", "plates", 12, 7), ("", "", 8, None),
    ]  # fmt: skip
    assert [(p["set_type"], p["weight_unit"]) for p in s["plan"]] == [
        ("warmup", ""), ("", ""), ("dropset", "plates"), ("", "")
    ]  # fmt: skip
    # Done: the warm-up with more than the work sets, the plates with a high number
    body = {
        "started_at": s["started_at"],
        "ended_at": "2026-11-02T19:00:00Z",
        "sets": [
            {"exercise_id": squat, "reps": 10, "weight": 150, "done": True, "set_type": "warmup"},
            {"exercise_id": squat, "reps": 5, "weight": 100, "done": True},
            {"exercise_id": squat, "reps": 4, "weight": 102.5, "done": True},
            {"exercise_id": press, "reps": 12, "weight": 9, "done": True, "set_type": "dropset",
             "weight_unit": "plates"},
        ],
    }  # fmt: skip
    r = await client.put(f"{API}/sessions/{s['id']}", json=body, headers=headers)
    assert r.status_code == 200, r.text
    assert [x["set_type"] for x in r.json()["sets"]] == ["warmup", "", "", "dropset"]

    # Records and volume: without the warm-up
    p = (await client.get(f"{API}/exercises/{squat}/progress", headers=headers)).json()
    assert p["records"]["best_weight"]["value"] == 102.5
    assert p["points"][0]["volume"] == 5 * 100 + 4 * 102.5 and p["points"][0]["sets"] == 2
    # Plates: repetitions count, the weight is no kg
    p = (await client.get(f"{API}/exercises/{press}/progress", headers=headers)).json()
    assert p["records"]["best_weight"] is None and p["records"]["max_reps"]["value"] == 12
    lst = (await client.get(f"{API}/sessions", headers=headers)).json()["items"]
    assert lst[0]["sets"] == 3 and lst[0]["volume"] == 5 * 100 + 4 * 102.5
    ov = (await client.get(f"{API}/overview", headers=headers)).json()
    assert ov["total_sessions"] == 1 and ov["routines"] == 1

    # Next time: the work sets follow the work sets of last time, not the warm-up
    start["started_at"] = "2026-11-09T18:00:00Z"
    again = (await client.post(f"{API}/sessions", json=start, headers=headers)).json()
    assert [(x["set_type"], x["weight"]) for x in again["sets"]][:3] == [
        ("warmup", 40), ("", 100), ("", 100)
    ]  # fmt: skip
    last = (await client.get(f"{API}/exercises/{squat}/last", headers=headers)).json()
    assert [x["set_type"] for x in last] == ["warmup", "", ""]

    # The export carries the kind and the unit
    r = await client.get(f"{API}/export?what=sets", headers=headers)
    assert r.status_code == 200, r.text
    head, *lines = r.text.strip().splitlines()
    assert "soort_set" in head and "eenheid_gewicht" in head
    assert sum("warmup" in line for line in lines) == 1 and sum("plates" in x for x in lines) == 1


async def test_several_weigh_ins_a_day(client, admin, rt):
    headers, _ = admin
    put = [
        {"day": "2026-11-01", "weight": 80.5},
        {"day": "2026-11-01", "time": "07:30", "weight": 80.1},
        {"day": "2026-11-01", "time": "21:00", "weight": 81.0, "note": "na het eten"},
        {"day": "2026-11-02", "time": "07:15", "weight": 80.0},
    ]
    for body in put:
        r = await client.put(f"{API}/weight", json=body, headers=headers)
        assert r.status_code == 200, r.text
    # The same day and time again: that weigh-in changes
    r = await client.put(
        f"{API}/weight",
        json={"day": "2026-11-01", "time": "07:30", "weight": 80.2},
        headers=headers,
    )
    assert r.status_code == 200
    rows = (await client.get(f"{API}/weight", headers=headers)).json()
    assert [(w["day"], w["time"], w["weight"]) for w in rows] == [
        ("2026-11-01", "", 80.5), ("2026-11-01", "07:30", 80.2), ("2026-11-01", "21:00", 81.0),
        ("2026-11-02", "07:15", 80.0),
    ]  # fmt: skip
    assert rows[2]["note"] == "na het eten"
    for bad in ("7:30", "24:00", "07:60", "0730"):
        r = await client.put(
            f"{API}/weight", json={"day": "2026-11-01", "time": bad, "weight": 80}, headers=headers
        )
        assert r.status_code == 422, bad

    # One weigh-in away, then the whole day
    r = await client.delete(f"{API}/weight/entry/{rows[1]['id']}", headers=headers)
    assert r.status_code == 204
    rows = (await client.get(f"{API}/weight", headers=headers)).json()
    assert [w["time"] for w in rows] == ["", "21:00", "07:15"]
    assert (await client.delete(f"{API}/weight/2026-11-01", headers=headers)).status_code == 204
    rows = (await client.get(f"{API}/weight", headers=headers)).json()
    assert [(w["day"], w["time"]) for w in rows] == [("2026-11-02", "07:15")]

    # A csv with times: several a day; the same day and time again changes nothing
    text = "2026-11-03 07:00;79,8\n2026-11-03 20:30;80,6\n2026-11-04;79,9\n"
    r = await client.post(f"{API}/weight/import", json={"text": text}, headers=headers)
    assert r.status_code == 200, r.text
    r = await client.post(f"{API}/weight/import", json={"text": text}, headers=headers)
    rows = (await client.get(f"{API}/weight", headers=headers)).json()
    assert [(w["day"], w["time"], w["weight"]) for w in rows] == [
        ("2026-11-02", "07:15", 80.0), ("2026-11-03", "07:00", 79.8),
        ("2026-11-03", "20:30", 80.6), ("2026-11-04", "", 79.9),
    ]  # fmt: skip
    # The overview shows the last weigh-in
    ov = (await client.get(f"{API}/overview", headers=headers)).json()
    assert ov["last_weight"] == {"day": "2026-11-04", "weight": 79.9}
    r = await client.get(f"{API}/export?what=weight", headers=headers)
    assert "2026-11-03 20:30" in r.text and "2026-11-04" in r.text


async def test_own_templates_and_sharing(client, admin, settings, rt):
    headers, _ = admin
    other = await _user(client, settings, "lotte@example.com")
    await client.get(f"{API}/exercises", headers=headers)
    squat = str(standard.standard_id("Squat"))
    r = await client.post(
        f"{API}/exercises",
        json={"name": "Slededuw", "category": "benen", "kind": "weight", "notes": "laag blijven"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    sled = r.json()["id"]
    routine = {
        "name": "Benen zwaar",
        "day_types": {"A": "amrap"},
        "items": [
            {"day": "A", "exercise_id": squat, "sets": 5, "reps": "5", "weight": 100},
            {"day": "A", "exercise_id": sled, "sets": 3, "reps": "20", "set_type": "dropset",
             "weight_unit": "plates", "weight": 4},
        ],
    }  # fmt: skip
    rid = (await client.post(f"{API}/routines", json=routine, headers=headers)).json()["id"]

    r = await client.post(f"{API}/routines/{rid}/template", headers=headers)
    assert r.status_code == 201, r.text
    tpl = r.json()
    assert tpl["is_template"] and not tpl["shared"] and tpl["mine"] and tpl["owner"] == ""
    assert tpl["day_types"] == {"A": "amrap"} and len(tpl["items"]) == 2
    assert tpl["exercises"][sled]["name"] == "Slededuw"
    # A template is no routine: not in the list, and no session starts from it
    assert [x["id"] for x in (await client.get(f"{API}/routines", headers=headers)).json()] == [rid]
    r = await client.post(f"{API}/sessions", json={"routine_id": tpl["id"]}, headers=headers)
    assert r.status_code == 404
    ov = (await client.get(f"{API}/overview", headers=headers)).json()
    assert ov["routines"] == 1

    # Not shared: the other user sees and uses nothing
    assert (await client.get(f"{API}/routine-templates", headers=other)).json() == []
    r = await client.post(f"{API}/routine-templates/{tpl['id']}/use", headers=other)
    assert r.status_code == 404
    r = await client.patch(
        f"{API}/routine-templates/{tpl['id']}", json={"shared": True}, headers=other
    )
    assert r.status_code == 404

    r = await client.patch(
        f"{API}/routine-templates/{tpl['id']}",
        json={"shared": True, "name": "Benen (sjabloon)"},
        headers=headers,
    )
    assert r.status_code == 200 and r.json()["shared"] and r.json()["name"] == "Benen (sjabloon)"
    r = await client.patch(f"{API}/routine-templates/{rid}", json={"shared": True}, headers=headers)
    assert r.status_code == 404  # a routine is no template

    seen = (await client.get(f"{API}/routine-templates", headers=other)).json()
    assert [(t["name"], t["mine"], t["owner"]) for t in seen] == [
        ("Benen (sjabloon)", False, "Jonas")
    ]
    assert seen[0]["exercises"][sled]["name"] == "Slededuw"
    # Shared is to look at and to use, not to change or delete
    r = await client.delete(f"{API}/routines/{tpl['id']}", headers=other)
    assert r.status_code == 404
    r = await client.post(f"{API}/routine-templates/{tpl['id']}/use", headers=other)
    assert r.status_code == 201, r.text
    mine = r.json()
    assert mine["name"] == "Benen (sjabloon)" and not mine["is_template"] and not mine["shared"]
    assert mine["day_types"] == {"A": "amrap"}
    # The own exercise of the maker became an own exercise of the user, with the same content
    theirs = {e["id"]: e for e in (await client.get(f"{API}/exercises", headers=other)).json()}
    copied = theirs[mine["items"][1]["exercise_id"]]
    assert copied["id"] != sled and copied["own"] and copied["name"] == "Slededuw"
    assert copied["notes"] == "laag blijven"
    assert mine["items"][0]["exercise_id"] == squat
    assert (mine["items"][1]["set_type"], mine["items"][1]["weight_unit"]) == ("dropset", "plates")
    # A second time: the exercise of before is used again
    r = await client.post(f"{API}/routine-templates/{tpl['id']}/use", headers=other)
    assert r.json()["items"][1]["exercise_id"] == copied["id"]
    assert len((await client.get(f"{API}/routines", headers=other)).json()) == 2

    # The maker uses the own template and deletes it; the routines made from it stay
    r = await client.post(f"{API}/routine-templates/{tpl['id']}/use", headers=headers)
    assert r.status_code == 201 and r.json()["items"][1]["exercise_id"] == sled
    assert (await client.delete(f"{API}/routines/{tpl['id']}", headers=headers)).status_code == 204
    assert (await client.get(f"{API}/routine-templates", headers=other)).json() == []
    assert len((await client.get(f"{API}/routines", headers=other)).json()) == 2


async def test_measurements_groups_order_and_times(client, admin, rt):
    headers, _ = admin

    async def kind(**body) -> dict:
        r = await client.post(f"{API}/measures", json=body, headers=headers)
        assert r.status_code == 201, r.text
        return r.json()

    waist = await kind(name="Taille", unit="cm")
    systolic = await kind(name="Bovendruk", unit="mmHg", group="Bloeddruk")
    steps = await kind(name="Stappen", unit="", chart="bar")
    assert (waist["group"], waist["chart"]) == ("", "")
    assert (systolic["group"], steps["chart"]) == ("Bloeddruk", "bar")
    r = await client.post(f"{API}/measures", json={"name": "x", "chart": "pie"}, headers=headers)
    assert r.status_code == 422

    # Renaming leaves the group and the chart alone, unless they are given
    r = await client.patch(
        f"{API}/measures/{systolic['id']}", json={"name": "Systolisch", "unit": "mmHg"},
        headers=headers,
    )  # fmt: skip
    assert r.json() == {
        "id": systolic["id"], "name": "Systolisch", "unit": "mmHg", "group": "Bloeddruk",
        "chart": "",
    }  # fmt: skip
    r = await client.patch(
        f"{API}/measures/{steps['id']}", json={"name": "Stappen", "unit": "", "group": "Beweging",
                                               "chart": ""},
        headers=headers,
    )  # fmt: skip
    assert (r.json()["group"], r.json()["chart"]) == ("Beweging", "")

    # The order: the named ones first, the rest behind
    r = await client.put(
        f"{API}/measures/order", json={"ids": [steps["id"], waist["id"]]}, headers=headers
    )
    assert r.status_code == 204
    names = [m["name"] for m in (await client.get(f"{API}/measures", headers=headers)).json()]
    assert names == ["Stappen", "Taille", "Systolisch"]

    # Several values a day, each with its time
    url = f"{API}/measures/{systolic['id']}/values"
    for body in (
        {"day": "2026-11-01", "value": 128},
        {"day": "2026-11-01", "time": "08:00", "value": 124},
        {"day": "2026-11-01", "time": "20:00", "value": 131, "note": "na het sporten"},
        {"day": "2026-11-01", "time": "08:00", "value": 125},
    ):
        r = await client.put(url, json=body, headers=headers)
        assert r.status_code == 200, r.text
    r = await client.put(url, json={"day": "2026-11-01", "time": "8u", "value": 1}, headers=headers)
    assert r.status_code == 422
    got = (await client.get(f"{API}/measures", headers=headers)).json()[2]["values"]
    assert [(v["time"], v["value"]) for v in got] == [("", 128), ("08:00", 125), ("20:00", 131)]
    r = await client.delete(f"{url}/entry/{got[1]['id']}", headers=headers)
    assert r.status_code == 204
    got = (await client.get(f"{API}/measures", headers=headers)).json()[2]["values"]
    assert [v["time"] for v in got] == ["", "20:00"]
    # A value of another kind is not deleted through this one
    r = await client.delete(
        f"{API}/measures/{waist['id']}/values/entry/{got[0]['id']}", headers=headers
    )
    assert r.status_code == 204
    assert len((await client.get(f"{API}/measures", headers=headers)).json()[2]["values"]) == 2
    assert (await client.delete(f"{url}/2026-11-01", headers=headers)).status_code == 204
    assert (await client.get(f"{API}/measures", headers=headers)).json()[2]["values"] == []


async def test_profile_reminders_and_start_screen(client, admin, rt):
    headers, _ = admin
    profile = (await client.get(f"{API}/profile", headers=headers)).json()
    assert (profile["remind_weigh_days"], profile["remind_routine_days"], profile["home"]) == (
        0, 0, []
    )  # fmt: skip
    profile.update(
        remind_weigh_days=3,
        remind_routine_days=7,
        home=["week", "weight", "week", "trophies", "x" * 21, "é"],
    )
    r = await client.put(f"{API}/profile", json=profile, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["home"] == ["week", "weight", "trophies"]  # once each, plain short names
    again = (await client.get(f"{API}/profile", headers=headers)).json()
    assert (again["remind_weigh_days"], again["remind_routine_days"]) == (3, 7)
    for bad in ({"remind_weigh_days": 366}, {"remind_routine_days": -1}, {"home": ["a"] * 21}):
        r = await client.put(f"{API}/profile", json={**profile, **bad}, headers=headers)
        assert r.status_code == 422, bad


async def test_reminders(client, admin, settings, rt):
    """A reminder goes once: after so many days without a weigh-in, and so many days before a
    routine ends. Only during the day, and never for a template or an archived routine."""
    headers, _ = admin
    other = await _user(client, settings, "lotte@example.com")
    profile = (await client.get(f"{API}/profile", headers=headers)).json()
    profile.update(remind_weigh_days=3, remind_routine_days=7)
    await client.put(f"{API}/profile", json=profile, headers=headers)
    # The other user has reminders off and gets nothing
    await client.put(f"{API}/weight", json={"day": "2026-10-01", "weight": 70}, headers=other)

    today = date(2026, 11, 10)
    noon = datetime(2026, 11, 10, 11, 0, tzinfo=UTC)

    async def notes() -> list[tuple[str, dict]]:
        async with maker(settings)() as session:
            rows = (await session.scalars(select(Notification).order_by(Notification.at))).all()
            return [(n.link or "", dict(n.params)) for n in rows if n.kind == "workouts"]

    # Never weighed: nothing to remind of
    assert await reminders.run_once(settings, noon) == 0
    await client.put(f"{API}/weight", json={"day": "2026-11-08", "weight": 80}, headers=headers)
    assert await reminders.run_once(settings, noon) == 0  # two days ago: not yet
    await client.delete(f"{API}/weight/2026-11-08", headers=headers)
    await client.put(
        f"{API}/weight", json={"day": "2026-11-06", "time": "07:30", "weight": 80}, headers=headers
    )
    # At night nothing goes
    assert await reminders.run_once(settings, datetime(2026, 11, 10, 2, 0, tzinfo=UTC)) == 0
    assert await reminders.run_once(settings, noon) == 1
    assert await notes() == [("/sport/workouts/gewicht", {"what": "weigh", "days": 4})]
    # Once for that gap; a new weigh-in starts a new one
    assert await reminders.run_once(settings, noon + timedelta(days=1)) == 0
    await client.put(f"{API}/weight", json={"day": "2026-11-11", "weight": 80}, headers=headers)
    assert await reminders.run_once(settings, datetime(2026, 11, 14, 11, 0, tzinfo=UTC)) == 1

    # Routines: one that ends within a week, one later, an archived one and a template
    await client.get(f"{API}/exercises", headers=headers)
    item = {"day": "A", "exercise_id": str(standard.standard_id("Squat")), "sets": 3, "reps": "5"}

    async def routine(name: str, end: str, **more) -> str:
        body = {"name": name, "start": "2026-10-01", "end": end, "items": [item], **more}
        r = await client.post(f"{API}/routines", json=body, headers=headers)
        assert r.status_code == 201, r.text
        return r.json()["id"]

    soon = await routine("Bijna klaar", "2026-11-15")
    await routine("Nog lang", "2026-12-31")
    await routine("Oud", "2026-11-12", archived=True)
    tpl = (await client.post(f"{API}/routines/{soon}/template", headers=headers)).json()
    assert tpl["end"] is None  # a template has no period
    assert await reminders._run(settings, today) == 1
    got = await notes()
    assert got[-1] == (
        f"/sport/workouts/schema/{soon}",
        {"what": "routine", "name": "Bijna klaar", "days": 5, "end": "2026-11-15"},
    )
    assert await reminders._run(settings, today + timedelta(days=1)) == 0
    # A new end date is a new reminder
    body = {"name": "Bijna klaar", "start": "2026-10-01", "end": "2026-11-17", "items": [item]}
    assert (
        await client.put(f"{API}/routines/{soon}", json=body, headers=headers)
    ).status_code == 200
    assert await reminders._run(settings, today + timedelta(days=1)) == 1
    assert (await notes())[-1][1]["days"] == 6
    # What was sent is remembered per user, small
    async with maker(settings)() as session:
        rows = (
            await session.scalars(select(Setting).where(Setting.key.like("workouts-reminded:%")))
        ).all()
    assert len(rows) == 1 and set(rows[0].value) == {"weigh", "routine"}
    assert list(rows[0].value["routine"].values()) == ["2026-11-17"]

    # The notification reads well in both languages
    for lang, texts in (
        (
            "nl",
            ["Je schema “Bijna klaar” loopt over 6 dagen af", "Je hebt je al 4 dagen niet gewogen"],
        ),
        (
            "en",
            [
                "Your routine “Bijna klaar” ends in 6 days",
                "You have not weighed yourself for 4 days",
            ],
        ),
    ):
        r = await client.get("/api/v1/notifications", headers={**headers, "Accept-Language": lang})
        assert r.status_code == 200, r.text
        got_texts = [n["text"] for n in r.json()["items"] if n["kind"] == "workouts"]
        assert set(texts) <= set(got_texts), got_texts
