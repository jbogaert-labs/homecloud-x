"""The import from wger, second round (migration 0086): the profile, templates, kinds of days and
sets, the unit of a weight, progression rules, several weigh-ins a day, writing an earlier
import again (`refresh`), a wger that renumbered its rows, and a wger in the own network that an
admin named for everyone. With a fake wger; the real one is covered by the test rig."""

from __future__ import annotations

import copy
import json
import uuid
from datetime import UTC, date
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select, update

from app.main import app
from app.models import BodyWeight, WorkoutExercise, WorkoutSession
from app.plugins import runtime
from app.workouts import standard, wger
from tests.factories import PASSWORD, create_user, maker

pytestmark = pytest.mark.anyio
API = "/api/v1/workouts"
TZ = ZoneInfo("Europe/Brussels")
BODY = {"url": "https://wger.example.be", "key": "geheim"}


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


# --- the small parts ------------------------------------------------------------------------


def test_day_and_time_of_a_weigh_in():
    assert wger.day_time("2026-10-30", TZ) == (date(2026, 10, 30), "")
    # Midnight is what a newer wger gave the entries of before it kept a time
    assert wger.day_time("2026-10-30T00:00:00+01:00", TZ) == (date(2026, 10, 30), "")
    assert wger.day_time("2026-10-30T07:30:41.5+01:00", TZ) == (date(2026, 10, 30), "07:30")
    # A wger that answers in UTC: the local time, as its own pages show it
    assert wger.day_time("2026-10-30T06:30:00Z", TZ) == (date(2026, 10, 30), "07:30")
    # ... unless that is another day: the day wger writes wins, with its own time
    assert wger.day_time("2026-10-30T23:30:00Z", TZ) == (date(2026, 10, 30), "23:30")
    assert wger.day_time("2026-10-30T07:30:00", TZ) == (date(2026, 10, 30), "07:30")
    assert wger.day_time("x", TZ) == (None, "") and wger.day_time(None, TZ) == (None, "")


def test_weight_units():
    assert wger.weight_of(100, 1, False) == (100, "") and wger.weight_of(100, None, False)[0] == 100
    assert wger.weight_of(100, 2, False) == (pytest.approx(45.36), "")
    assert wger.weight_of(100, None, True) == (pytest.approx(45.36), "")
    assert wger.weight_of(7, 4, True) == (7, "plates")  # no pounds: a number of plates
    assert wger.weight_of(10.5, 5, False) == (10.5, "kmh") and wger.weight_of(6, "6", False) == (
        6,
        "mph",
    )
    assert wger.weight_of(80, 3, False) == (None, "") and wger.weight_of(None, 1, False) == (
        None,
        "",
    )
    assert wger.kg(7, 4, False) is None and wger.kg(50, 1, False) == 50


def test_order_of_sets_of_one_moment():
    def order(rows):
        return [r["n"] for r in sorted(rows, key=lambda r: wger.log_order(r, TZ))]

    at = "2026-11-03T00:00:00+01:00"
    # Up to wger 2.5: the number of the row, as a number
    old = [{"id": 10, "n": 2}, {"id": 9, "n": 1}, {"id": 100, "n": 3}]
    assert order([{**r, "date": at} for r in old]) == [1, 2, 3]
    # A later set stands later whatever its id is
    assert (
        order([{"id": 1, "date": "2026-11-03T10:00:00+01:00", "n": 2}, {**old[2], "date": at}])[0]
        == 3
    )

    def v7(ms: int, random: int) -> str:
        """A UUID of version 7: 48 bits of time in ms, the version, then random bits."""
        return str(uuid.UUID(int=(ms << 80) | (7 << 76) | (2 << 62) | random))

    # From wger 2.6 on: the millisecond inside a UUID of version 7, not its random rest
    first, second = v7(1_780_000_000_000, 0xFFF << 64 | 99), v7(1_780_000_000_001, 1)
    assert uuid.UUID(first).version == 7 and first[:13] < second[:13] and first[14:] > second[14:]
    rows = [{"id": second, "date": at, "n": 2}, {"id": first, "date": at, "n": 1}]
    assert order(rows) == [1, 2]
    # Rows of one millisecond got their id in the upgrade: as wger lists them, by repetitions
    # and then by weight
    ms = 1_780_000_000_000
    rows = [
        {"id": v7(ms, 0x100 << 64), "date": at, "repetitions": "8", "weight": "50", "n": 3},
        {"id": v7(ms, 0xF00 << 64), "date": at, "repetitions": "5", "weight": "30", "n": 1},
        {"id": v7(ms, 0xA00 << 64), "date": at, "repetitions": "8", "weight": "40", "n": 2},
    ]
    assert order(rows) == [1, 2, 3]
    # Any other id (no version 7) says nothing about when: the same order
    other = [{**r, "id": str(uuid.UUID(int=9 - r["n"], version=4))} for r in rows]
    assert order(other) == [1, 2, 3]
    assert wger.log_order({"id": None, "date": None}, TZ)[1:] == (1, 0, 0.0, 0.0, "")


def test_weeks_of_an_iteration():
    assert wger.cycle_weeks(True, 3) == 1 and wger.cycle_weeks(True, 7) == 1
    assert wger.cycle_weeks(True, 10) == 2
    assert wger.cycle_weeks(False, 7) == 1 and wger.cycle_weeks(False, 14) == 2
    assert wger.cycle_weeks(False, 4) is None and wger.cycle_weeks(True, 0) is None


def _rule(iteration=2, value="2.5", operation="+", step="abs", repeat=True, requirements=None):
    return {"iteration": iteration, "value": value, "operation": operation, "step": step,
            "repeat": repeat, "requirements": requirements}  # fmt: skip


def _first(value):
    return {"iteration": 1, "value": str(value), "operation": "r", "step": "na", "repeat": False}


def test_rules_of_one_value():
    assert wger.rule_of([_first(60)]) == ("none", None, False)
    assert wger.rule_of(None) == ("none", None, False) and wger.rule_of([]) == ("none", None, False)
    assert wger.rule_of([_first(60), _rule()]) == ("step", 2.5, False)
    gated = _rule(requirements={"rules": ["weight", "repetitions"]})
    assert wger.rule_of([_first(60), gated]) == ("step", 2.5, True)
    assert wger.rule_of([_first(60), _rule(requirements={"rules": []})]) == ("step", 2.5, False)
    for other in (
        _rule(step="percent"),
        _rule(operation="-"),
        _rule(operation="r", step="na"),
        _rule(repeat=False),
        _rule(iteration=3),
        _rule(value="0"),
    ):
        assert wger.rule_of([_first(60), other]) == ("other", None, False), other
    assert wger.rule_of([_first(60), _rule(), _rule(iteration=5)])[0] == "other"


def test_progression_from_the_rules_of_wger():
    def entry(**configs):
        return {"weight_unit": 1, "repetition_unit": 1, **configs}

    base = {"weight_configs": [_first(60)], "repetitions_configs": [_first(8)]}
    assert wger.progression_of(entry(**base), 1, False) == (None, False)
    # The same weight more every iteration: every so many weeks
    up = entry(weight_configs=[_first(60), _rule()], repetitions_configs=[_first(8)])
    assert wger.progression_of(up, 1, False) == (
        {"mode": "week", "every": 1, "weight_step": 2.5},
        False,
    )
    assert wger.progression_of(up, 2, False)[0] == {"mode": "week", "every": 2, "weight_step": 2.5}
    # An iteration that is no number of weeks has no counterpart here
    assert wger.progression_of(up, None, False) == (None, True)
    # Pounds become kg; plates stay a number
    assert wger.progression_of({**up, "weight_unit": 2}, 1, False)[0]["weight_step"] == 1.13
    assert wger.progression_of({**up, "weight_unit": None}, 1, True)[0]["weight_step"] == 1.13
    assert wger.progression_of({**up, "weight_unit": 4}, 1, True)[0]["weight_step"] == 2.5
    assert wger.progression_of({**up, "weight_unit": 3}, 1, False) == (None, True)  # body weight
    # Weight and repetitions together, and the top of the range moving along
    both = entry(
        weight_configs=[_first(60), _rule()],
        repetitions_configs=[_first(8), _rule(value="1")],
        max_repetitions_configs=[_first(12), _rule(value="1")],
    )
    assert wger.progression_of(both, 1, False)[0] == {
        "mode": "week", "every": 1, "weight_step": 2.5, "reps_step": 1
    }  # fmt: skip
    # Only when the planned sets were reached: add whenever everything succeeded
    gated = entry(
        weight_configs=[_first(60), _rule(requirements={"rules": ["repetitions"]})],
        repetitions_configs=[_first(5)],
    )
    assert wger.progression_of(gated, None, False) == (
        {"mode": "linear", "weight_step": 2.5},
        False,
    )
    # What has no counterpart: the first week stays and the entry is counted
    for lost in (
        entry(weight_configs=[_first(60), _rule(step="percent")]),
        entry(repetitions_configs=[_first(8), _rule(value="0.5")]),
        entry(repetitions_configs=[_first(60), _rule(value="5")], repetition_unit=3),  # seconds
        entry(set_nr_configs=[_first(3), _rule(value="1")]),
        entry(rest_configs=[_first(90), _rule(value="10")]),
        entry(weight_configs=[_first(60)], max_weight_configs=[_first(70), _rule()]),
        entry(
            weight_configs=[_first(60), _rule()],
            repetitions_configs=[_first(8), _rule(value="1", requirements={"rules": ["weight"]})],
        ),
    ):
        assert wger.progression_of(lost, 1, False) == (None, True), lost


def test_description_as_notes():
    html = (
        "<p>Lig op de bank, de stang boven de ogen.</p>\n<ul><li>Voeten op de grond</li>"
        "<li>Adem &amp; span aan</li></ul><script>alert(1)</script>"
    )
    assert wger.plain(html) == (
        "Lig op de bank, de stang boven de ogen.\nVoeten op de grond\nAdem & span aan"
    )
    assert wger.plain("") == "" and wger.plain("gewoon  tekst") == "gewoon tekst"
    info = {
        "translations": [
            {"language": 1, "description": "<p>Deutsch</p>", "notes": []},
            {"language": 2, "description": "<p>Lower the bar</p>",
             "notes": [{"comment": "Keep your  back flat"}, {"comment": ""}, "x"]},
        ]
    }  # fmt: skip
    langs = {"1": "de", "2": "en", "6": "nl"}
    assert wger.description_of(info, langs) == "Lower the bar\n- Keep your back flat"
    info["translations"].append({"language": 6, "description": "<p>Laat de stang zakken</p>"})
    assert wger.description_of(info, langs) == "Laat de stang zakken"
    assert wger.description_of({"translations": [info["translations"][0]]}, langs) == "Deutsch"
    assert wger.description_of({}, langs) == ""
    long = {"translations": [{"language": 2, "description": "a" * 5000}]}
    assert len(wger.description_of(long, langs)) == wger.NOTES


def test_the_wger_an_admin_named():
    assert wger.origin("https://Wger.Example.be/") == ("https", "wger.example.be", 443)
    assert wger.origin("http://192.168.1.20:8000/api/v2") == ("http", "192.168.1.20", 8000)
    assert wger.origin("ftp://x") is None and wger.origin("http://x:abc") is None
    state = {"workouts": {"options": {"wger_url": "http://192.168.1.20:8000"}}}
    assert wger.lan_allowed(state, "http://192.168.1.20:8000/")
    assert wger.lan_allowed(state, "http://192.168.1.20:8000/api/v2")
    assert not wger.lan_allowed(state, "http://192.168.1.20:8001")
    assert not wger.lan_allowed(state, "https://192.168.1.20:8000")
    assert not wger.lan_allowed(state, "http://192.168.1.21:8000")
    assert not wger.lan_allowed({}, "http://192.168.1.20:8000") and not wger.lan_allowed(state, "x")
    assert wger.configured(state) == "http://192.168.1.20:8000" and wger.configured({}) == ""
    # The address may be set at either plugin
    other = {"voeding": {"options": {"wger_url": "https://wger.example.be"}}}
    assert wger.lan_allowed(other, "https://wger.example.be/")
    assert wger.configured(other) == "https://wger.example.be"


# --- a fake wger ----------------------------------------------------------------------------


def _page(rows):
    return {"count": len(rows), "next": None, "previous": None, "results": rows}


def _fake(data: dict, calls: list[str] | None = None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request.url.path)
        if request.url.path not in data:
            return httpx.Response(404, json={"detail": "Not found."})
        found = data[request.url.path]
        return httpx.Response(
            200, content=json.dumps(_page(found) if isinstance(found, list) else found)
        )

    return httpx.MockTransport(handler)


def _info(wger_id: int, name: str, category: str = "Legs", description: str = "") -> dict:
    return {
        "id": wger_id,
        "category": {"name": category},
        "translations": [{"name": name, "language": 2, "description": description, "notes": []}],
    }


def _entry(n: int, exercise: int, sets: int, reps: int, **more) -> dict:
    return {
        "id": n,
        "exercise": exercise,
        "type": "normal",
        "repetition_unit": 1,
        "weight_unit": 1,
        "set_nr_configs": [_first(sets)],
        "repetitions_configs": [_first(reps)],
        **more,
    }


def _wger() -> dict:
    """A wger 2.5 (numbers for every id) with a profile, a routine with kinds of days and sets,
    a weight in plates, rules, two templates, sessions, weigh-ins and measurements."""
    log = {"routine": 7, "repetitions_unit": 1, "weight_unit": 1, "rir": None, "rest": None,
           "notes": None, "iteration": 1}  # fmt: skip
    return {
        "/api/v2/version/": "2.5",
        "/api/v2/userprofile/": [
            {
                "weight_unit": "kg",
                "height": 181,
                "birthdate": "1996-05-07",
                "age": 30,
                "gender": "1",
                "workout_reminder_active": True,
                "workout_reminder": 10,
                "num_days_weight_reminder": 3,
            }
        ],
        "/api/v2/language/": [{"id": 2, "short_name": "en"}, {"id": 6, "short_name": "nl"}],
        "/api/v2/weightentry/": [
            {"id": 2, "date": "2026-11-01T21:00:00+01:00", "weight": "81.20"},
            {"id": 1, "date": "2026-11-01T07:30:00+01:00", "weight": "80.50"},
            {"id": 3, "date": "2026-11-02T00:00:00+01:00", "weight": "80.90"},
        ],
        "/api/v2/routine/": [
            {
                "id": 7,
                "name": "Push Pull",
                "description": "",
                "start": "2026-10-05",
                "end": "2026-12-27",
                "fit_in_week": True,
                "is_template": False,
            },
            {
                "id": 8,
                "name": "Sjabloon 5x5",
                "description": "",
                "start": "2026-10-05",
                "end": "2026-12-27",
                "fit_in_week": False,
                "is_template": True,
                "is_public": True,
            },
        ],  # fmt: skip
        # A wger that keeps a template apart has it here only
        "/api/v2/templates/": [
            {"id": 8, "name": "Sjabloon 5x5", "description": "", "is_template": True},
            {"id": 9, "name": "Sjabloon benen", "description": "los", "is_template": True},
        ],
        "/api/v2/routine/7/structure/": {
            "id": 7,
            "days": [
                {
                    "id": 31,
                    "name": "Push",
                    "is_rest": False,
                    "type": "enom",
                    "slots": [
                        {
                            "entries": [
                                _entry(101, 615, 2, 10, type="warmup", weight_configs=[_first(40)])
                            ]
                        },
                        {
                            "entries": [
                                _entry(102, 615, 5, 5, weight_configs=[_first(100), _rule()])
                            ]
                        },
                        {
                            "entries": [
                                _entry(
                                    103,
                                    900,
                                    3,
                                    12,
                                    type="dropset",
                                    weight_unit=4,
                                    weight_configs=[_first(7), _rule(value="1")],
                                    repetitions_configs=[_first(12), _rule(value="1")],
                                )
                            ]
                        },
                    ],
                },
                {"id": 32, "name": "Rust", "is_rest": True, "type": "custom", "slots": []},
                {
                    "id": 33,
                    "name": "Push",  # the same name twice
                    "is_rest": False,
                    "type": "amrap",
                    "slots": [
                        {
                            "entries": [
                                _entry(
                                    104,
                                    901,
                                    3,
                                    8,
                                    weight_configs=[
                                        _first(50),
                                        _rule(requirements={"rules": ["repetitions"]}),
                                    ],
                                )
                            ]
                        },
                        {
                            "entries": [
                                _entry(
                                    105,
                                    902,
                                    3,
                                    8,
                                    weight_configs=[_first(30), _rule(step="percent", value="5")],
                                )
                            ]
                        },
                    ],
                },
            ],
        },  # fmt: skip
        "/api/v2/routine/8/structure/": {
            "id": 8,
            "days": [
                {
                    "id": 41,
                    "name": "A",
                    "is_rest": False,
                    "type": "custom",
                    "slots": [{"entries": [_entry(110, 615, 5, 5)]}],
                }
            ],
        },  # fmt: skip
        "/api/v2/routine/9/structure/": {
            "id": 9,
            "days": [
                {
                    "id": 42,
                    "name": "Benen",
                    "is_rest": False,
                    "type": "tabata",
                    "slots": [{"entries": [_entry(111, 902, 4, 20)]}],
                }
            ],
        },  # fmt: skip
        "/api/v2/exerciseinfo/615/": _info(615, "Squats"),
        "/api/v2/exerciseinfo/900/": _info(900, "Leg press machine", description="<p>Duw weg.</p>"),
        "/api/v2/exerciseinfo/901/": _info(901, "Hack squat machine"),
        "/api/v2/exerciseinfo/902/": _info(902, "Sissy squats"),
        "/api/v2/workoutsession/": [
            {
                "id": 1,
                "routine": 7,
                "day": 31,
                "notes": "goed",
                "impression": "3",
                "date": "2026-11-03",
                "time_start": "18:00:00",
                "time_end": "19:05:00",
            },
            {
                "id": 2,
                "routine": 7,
                "day": 33,
                "notes": "",
                "impression": "2",
                "date": "2026-11-05",
                "time_start": None,
                "time_end": None,
            },
        ],  # fmt: skip
        "/api/v2/workoutlog/": [
            {
                **log,
                "id": 11,
                "session": 1,
                "exercise": 615,
                "slot_entry": 101,
                "repetitions": "10",
                "weight": "40",
                "date": "2026-11-03T18:01:00+01:00",
            },
            {
                **log,
                "id": 12,
                "session": 1,
                "exercise": 615,
                "slot_entry": 102,
                "repetitions": "5",
                "weight": "100",
                "date": "2026-11-03T18:10:00+01:00",
                "rest": 120,
            },
            {
                **log,
                "id": 13,
                "session": 1,
                "exercise": 900,
                "slot_entry": 103,
                "repetitions": "12",
                "weight": "7",
                "weight_unit": 4,
                "date": "2026-11-03T18:30:00+01:00",
            },
            {
                **log,
                "id": 14,
                "session": 2,
                "exercise": 901,
                "slot_entry": None,
                "repetitions": "8",
                "weight": "50",
                "date": "2026-11-05T00:00:00+01:00",
            },
        ],  # fmt: skip
        "/api/v2/measurement-category/": [
            {"id": 5, "name": "Taille", "unit": "cm"},
            {"id": 6, "name": "Slaap", "unit": "min", "chart_type": "bar"},
        ],
        "/api/v2/measurement/": [
            {"id": 21, "category": 5, "date": "2026-11-01", "value": 86, "notes": ""},
            {"id": 22, "category": 6, "date": "2026-11-01", "value": 430, "notes": "kort"},
        ],
    }


def _renumbered(data: dict) -> dict:
    """The same wger after its upgrade to 2.6: sessions, logs, measurements and their categories
    carry a UUID, the measurements a moment (midnight) instead of a day."""

    def uid(kind: int, n) -> str:
        return f"0193a0b0-{kind:04x}-7000-8000-{int(n):012x}"

    out = copy.deepcopy(data)
    out["/api/v2/version/"] = "2.6"
    for s in out["/api/v2/workoutsession/"]:
        s["id"] = uid(1, s["id"])
        s["datetime_start"] = f"{s['date']}T{s['time_start']}+01:00" if s["time_start"] else None
        s["datetime_end"] = f"{s['date']}T{s['time_end']}+01:00" if s["time_end"] else None
    for row in out["/api/v2/workoutlog/"]:
        row["id"], row["session"] = uid(2, row["id"]), uid(1, row["session"])
    for c in out["/api/v2/measurement-category/"]:
        c["id"] = uid(3, c["id"])
    for m in out["/api/v2/measurement/"]:
        m["id"], m["category"] = uid(4, m["id"]), uid(3, m["category"])
        m["date"] = f"{m['date']}T00:00:00+01:00"
    return out


async def _import(client, headers, monkeypatch, data: dict, **more) -> dict:
    monkeypatch.setattr(wger, "transport", lambda: _fake(data))
    r = await client.post(f"{API}/overnemen/wger", json={**BODY, **more}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def _sessions(client, headers) -> list[dict]:
    lst = (await client.get(f"{API}/sessions", headers=headers)).json()["items"]
    out = [(await client.get(f"{API}/sessions/{s['id']}", headers=headers)).json() for s in lst]
    return sorted(out, key=lambda s: s["started_at"])


# --- what comes along -----------------------------------------------------------------------


async def test_import_brings_the_rest_of_wger(client, admin, rt, monkeypatch):
    headers, _ = admin
    out = await _import(client, headers, monkeypatch, _wger())
    assert out["source"] == {
        "weights": 3, "routines": 1, "templates": 2, "sessions": 2, "sets": 4, "measures": 2
    }  # fmt: skip
    assert {k: out[k] for k in out["source"]} == out["source"] and out["skipped"] == 0
    assert out["here"] == {"sessions": 2, "sets": 4} and out["refreshed"] == 0
    assert out["progressions"] == 3 and out["rules_skipped"] == 1 and out["merged"] == 0
    assert out["profile"] == [
        "height", "birth_year", "sex", "remind_weigh", "remind_routine"
    ]  # fmt: skip

    # The profile: what wger knew, and its reminders through the notification centre
    profile = (await client.get(f"{API}/profile", headers=headers)).json()
    assert (profile["height_cm"], profile["birth_year"], profile["sex"]) == (181, 1996, "m")
    assert profile["unit"] == "kg"
    assert (profile["remind_weigh_days"], profile["remind_routine_days"]) == (3, 10)

    # Every weigh-in of a day, with its time; midnight is no time
    weight = (await client.get(f"{API}/weight", headers=headers)).json()
    assert [(w["day"], w["time"], w["weight"]) for w in weight] == [
        ("2026-11-01", "07:30", 80.5), ("2026-11-01", "21:00", 81.2), ("2026-11-02", "", 80.9)
    ]  # fmt: skip

    ex = {e["id"]: e for e in (await client.get(f"{API}/exercises", headers=headers)).json()}
    names = {e["name"]: e for e in ex.values()}
    assert (
        names["Leg press machine"]["notes"] == "Duw weg." and names["Sissy squats"]["notes"] == ""
    )

    # The routine: kinds of days and sets, the unit of the weight, and the rules as a progression
    routines = (await client.get(f"{API}/routines", headers=headers)).json()
    assert [r["name"] for r in routines] == ["Push Pull"]  # no template among the routines
    routine = routines[0]
    assert routine["day_types"] == {"Push": "emom", "Push 2": "amrap"}
    items = [
        (i["day"], ex[i["exercise_id"]]["name"], i["set_type"], i["weight"], i["weight_unit"],
         i["progression"])
        for i in routine["items"]
    ]  # fmt: skip
    assert items == [
        ("Push", "Squat", "warmup", 40, "", None),
        ("Push", "Squat", "", 100, "", {"mode": "week", "every": 1, "weight_step": 2.5}),
        ("Push", "Leg press machine", "dropset", 7, "plates",
         {"mode": "week", "every": 1, "weight_step": 1.0, "reps_step": 1}),
        ("Push 2", "Hack squat machine", "", 50, "", {"mode": "linear", "weight_step": 2.5}),
        ("Push 2", "Sissy squats", "", 30, "", None),  # a percentage: the first week stays
    ]  # fmt: skip

    # The templates are own templates, not shared, whatever wger says about public
    mine = (await client.get(f"{API}/routine-templates", headers=headers)).json()
    assert sorted((t["name"], t["mine"], t["shared"]) for t in mine) == [
        ("Sjabloon 5x5", True, False), ("Sjabloon benen", True, False)
    ]  # fmt: skip
    legs = next(t for t in mine if t["name"] == "Sjabloon benen")
    assert legs["day_types"] == {"Benen": "tabata"} and len(legs["items"]) == 1

    # A set is of the kind of its entry in the routine; the session knows its day
    first, second = await _sessions(client, headers)
    assert (first["day"], first["day_type"], second["day"]) == ("Push", "emom", "Push 2")
    assert [(ex[s["exercise_id"]]["name"], s["set_type"], s["weight"], s["weight_unit"])
            for s in first["sets"]] == [
        ("Squat", "warmup", 40, ""), ("Squat", "", 100, ""),
        ("Leg press machine", "dropset", 7, "plates"),
    ]  # fmt: skip
    assert second["sets"][0]["set_type"] == ""

    # The kinds of measurements: bars where wger draws bars
    kinds = {m["name"]: m for m in (await client.get(f"{API}/measures", headers=headers)).json()}
    assert kinds["Slaap"]["chart"] == "bar" and kinds["Taille"]["chart"] == ""

    # Again: nothing twice, and nothing new
    again = await _import(client, headers, monkeypatch, _wger())
    assert (again["sessions"], again["sets"], again["exercises"]) == (0, 0, 0)
    assert again["here"] == {"sessions": 2, "sets": 4} and again["profile"] == []
    assert (again["routines"], again["templates"], again["weights"], again["measures"]) == (
        1, 2, 3, 2
    )  # fmt: skip
    assert len((await client.get(f"{API}/routine-templates", headers=headers)).json()) == 2
    assert len((await client.get(f"{API}/weight", headers=headers)).json()) == 3


async def test_profile_here_stays(client, admin, rt, monkeypatch):
    """What is filled in here stays, and a reminder that was turned off here stays off."""
    headers, _ = admin
    saved = (await client.get(f"{API}/profile", headers=headers)).json()
    saved.update(height_cm=175, sex="v", remind_weigh_days=0)
    assert (await client.put(f"{API}/profile", json=saved, headers=headers)).status_code == 200
    data = _wger()
    data["/api/v2/userprofile/"][0]["weight_unit"] = "lb"
    out = await _import(client, headers, monkeypatch, data)
    assert out["profile"] == ["birth_year"]
    profile = (await client.get(f"{API}/profile", headers=headers)).json()
    assert (profile["height_cm"], profile["birth_year"], profile["sex"]) == (175, 1996, "v")
    assert (profile["unit"], profile["remind_weigh_days"], profile["remind_routine_days"]) == (
        "kg", 0, 0
    )  # fmt: skip


async def test_profile_in_pounds_and_an_empty_one(client, admin, rt, monkeypatch):
    headers, _ = admin
    data = _wger()
    data["/api/v2/userprofile/"] = [
        {"weight_unit": "lb", "gender": "1", "workout_reminder_active": False,
         "workout_reminder": 14, "num_days_weight_reminder": 0}
    ]  # fmt: skip
    out = await _import(client, headers, monkeypatch, data)
    # wger starts every profile as a man: not taken from a profile that was never filled in
    assert out["profile"] == ["unit"]
    profile = (await client.get(f"{API}/profile", headers=headers)).json()
    assert (profile["unit"], profile["sex"], profile["height_cm"]) == ("lb", "", None)
    assert (profile["remind_weigh_days"], profile["remind_routine_days"]) == (0, 0)
    # The weights are pounds then: 80.50 lb
    weight = (await client.get(f"{API}/weight", headers=headers)).json()
    assert weight[0]["weight"] == pytest.approx(36.51)


# --- an earlier import ----------------------------------------------------------------------


async def test_a_weigh_in_without_a_time_gets_its_time(client, admin, settings, rt, monkeypatch):
    """An earlier import kept one weight per day. With the times that row becomes the entry it
    was, and the others of the day come next to it."""
    headers, _ = admin
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()["id"]
    async with maker(settings)() as session:
        for day, weight in ((date(2026, 11, 1), 81.2), (date(2026, 11, 3), 79.0)):
            session.add(BodyWeight(owner_id=uuid.UUID(me), day=day, time="", weight=weight))
        await session.commit()
    data = _wger()
    data["/api/v2/weightentry/"].append(
        {"id": 4, "date": "2026-11-03T06:45:00+01:00", "weight": "79.40"}
    )
    out = await _import(client, headers, monkeypatch, data)
    assert out["weights"] == 4
    weight = (await client.get(f"{API}/weight", headers=headers)).json()
    assert [(w["day"], w["time"], w["weight"]) for w in weight] == [
        ("2026-11-01", "07:30", 80.5),
        ("2026-11-01", "21:00", 81.2),  # the row of before, now with its time
        ("2026-11-02", "", 80.9),
        ("2026-11-03", "06:45", 79.4),  # the only one of that day: the row of before, corrected
    ]


async def test_refresh_writes_a_session_again(client, admin, settings, rt, monkeypatch):
    headers, _ = admin
    await _import(client, headers, monkeypatch, _wger())
    first, _second = await _sessions(client, headers)
    # Changed here: a name, another note and one set less
    body = {
        "name": "Zware dag",
        "started_at": first["started_at"],
        "notes": "hier aangepast",
        "sets": [{k: s[k] for k in ("exercise_id", "reps", "weight", "done")}
                 for s in first["sets"][:1]],
    }  # fmt: skip
    r = await client.put(f"{API}/sessions/{first['id']}", json=body, headers=headers)
    assert r.status_code == 200, r.text
    # wger has a rest for the first set now
    data = _wger()
    data["/api/v2/workoutlog/"][0]["rest"] = 45

    out = await _import(client, headers, monkeypatch, data)
    assert (out["sessions"], out["refreshed"]) == (0, 0)
    kept = (await _sessions(client, headers))[0]
    assert kept["notes"] == "hier aangepast" and len(kept["sets"]) == 1

    out = await _import(client, headers, monkeypatch, data, refresh=True)
    assert (out["sessions"], out["sets"], out["refreshed"]) == (0, 0, 2)
    assert out["here"] == {"sessions": 2, "sets": 4}
    again = (await _sessions(client, headers))[0]
    assert again["id"] == first["id"] and again["name"] == "Zware dag"
    assert again["notes"] == "goed" and [s["rest_s"] for s in again["sets"]] == [45, 120, None]
    assert [s["set_type"] for s in again["sets"]] == ["warmup", "", "dropset"]


async def test_refresh_moves_an_own_exercise_to_the_standard_one(
    client, admin, settings, rt, monkeypatch
):
    """An earlier import made an own "Squats" and "Leg press machine". Since "Squats" is read as
    the standard "Squat", a refresh moves the sets over; an exercise with notes of the user and
    one without a standard counterpart stay, the latter with its description from wger."""
    headers, _ = admin
    me = uuid.UUID((await client.get("/api/v1/auth/me", headers=headers)).json()["id"])
    await client.get(f"{API}/exercises", headers=headers)  # the standard exercises
    async with maker(settings)() as session:
        squat = standard.standard_id("Squat")
        own = [
            WorkoutExercise(owner_id=me, name="Squats", category="benen", kind="weight",
                            wger_id="615"),
            WorkoutExercise(owner_id=me, name="Leg press machine", category="benen",
                            kind="weight", wger_id="900"),
            WorkoutExercise(owner_id=me, name="Sissy squats", category="benen", kind="weight",
                            wger_id="902", notes="mijn eigen uitleg"),
        ]  # fmt: skip
        session.add_all(own)
        await session.commit()
        ids = [e.id for e in own]
    r = await client.post(f"{API}/sessions", json={}, headers=headers)
    assert r.status_code == 201, r.text
    manual = r.json()["id"]
    body = {
        "started_at": r.json()["started_at"],
        "sets": [{"exercise_id": str(ids[0]), "reps": 5, "weight": 90, "done": True}],
    }
    r = await client.put(f"{API}/sessions/{manual}", json=body, headers=headers)
    assert r.status_code == 200, r.text

    out = await _import(client, headers, monkeypatch, _wger())
    # Without refresh the own exercises stay in use; only the hack squat is new
    assert out["merged"] == 0 and out["exercises"] == 1
    out = await _import(client, headers, monkeypatch, _wger(), refresh=True)
    assert out["merged"] == 1 and out["exercises"] == 0

    ex = {e["id"]: e for e in (await client.get(f"{API}/exercises", headers=headers)).json()}
    names = {e["name"]: e for e in ex.values()}
    assert "Squats" not in names and str(ids[0]) not in ex
    assert names["Leg press machine"]["id"] == str(ids[1])
    assert names["Leg press machine"]["notes"] == "Duw weg."
    assert names["Sissy squats"]["notes"] == "mijn eigen uitleg"
    # The set of the session made here moved to the standard exercise too
    s = (await client.get(f"{API}/sessions/{manual}", headers=headers)).json()
    assert s["sets"][0]["exercise_id"] == str(squat)
    first = (await _sessions(client, headers))[0]
    assert {ex[x["exercise_id"]]["name"] for x in first["sets"]} >= {"Squat", "Leg press machine"}


async def test_after_wger_renumbered_nothing_comes_twice(client, admin, settings, rt, monkeypatch):
    """wger 2.6 gave sessions, logs, measurements and their categories a new id. An import from
    before that upgrade is recognised: sessions by their start, categories by name and unit."""
    headers, _ = admin
    old = _wger()
    # As an earlier version of the import named a category in a group
    await _import(client, headers, monkeypatch, old)
    before = await _sessions(client, headers)
    kinds = (await client.get(f"{API}/measures", headers=headers)).json()
    # One session as SQLite kept it before: the local time, read back as UTC
    async with maker(settings)() as session:
        ws = await session.scalar(
            select(WorkoutSession).where(WorkoutSession.id == uuid.UUID(before[0]["id"]))
        )
        assert ws is not None and ws.wger_id == "s:1"
        local = wger._utc(ws.started_at).astimezone(TZ)
        await session.execute(
            update(WorkoutSession)
            .where(WorkoutSession.id == ws.id)
            .values(started_at=local.replace(tzinfo=UTC))
        )
        await session.commit()

    new = _renumbered(old)
    out = await _import(client, headers, monkeypatch, new)
    assert (out["sessions"], out["sets"], out["refreshed"]) == (0, 0, 0)
    assert out["here"] == {"sessions": 2, "sets": 4} and out["measures"] == 2
    after = await _sessions(client, headers)
    assert sorted(s["id"] for s in after) == sorted(s["id"] for s in before)
    again = (await client.get(f"{API}/measures", headers=headers)).json()
    assert sorted((m["id"], m["name"], len(m["values"])) for m in again) == sorted(
        (m["id"], m["name"], len(m["values"])) for m in kinds
    )
    # The sessions carry the new id now: the next import knows them without the detour
    async with maker(settings)() as session:
        ids = (await session.scalars(select(WorkoutSession.wger_id))).all()
    assert all(i.startswith("s:0193a0b0-0001-") for i in ids), ids

    # With refresh the moved start is put right as well
    out = await _import(client, headers, monkeypatch, new, refresh=True)
    assert (out["sessions"], out["refreshed"]) == (0, 2)
    fixed = await _sessions(client, headers)
    assert [s["id"] for s in fixed] == [s["id"] for s in before]
    assert [s["started_at"][:16] for s in fixed] == [s["started_at"][:16] for s in before]


async def test_twins_stay_two_after_wger_renumbered(client, admin, rt, monkeypatch):
    """Two measurement kinds with one name and unit, and two sessions that start together (of
    two routines): after wger gave them new ids each one finds its own again, whatever the
    order in which wger lists them."""
    headers, _ = admin
    old = _wger()
    old["/api/v2/measurement-category/"].append({"id": 8, "name": "Taille", "unit": "cm"})
    old["/api/v2/measurement/"] += [
        {"id": 23, "category": 8, "date": "2026-11-02", "value": 90, "notes": ""},
        {"id": 24, "category": 8, "date": "2026-11-09", "value": 91, "notes": ""},
    ]
    # A second session on the day of session 2, without a routine and without a time
    old["/api/v2/workoutsession/"].append(
        {"id": 3, "routine": None, "day": None, "notes": "", "impression": "2",
         "date": "2026-11-05", "time_start": None, "time_end": None}
    )  # fmt: skip
    old["/api/v2/workoutlog/"].append(
        {**old["/api/v2/workoutlog/"][3], "id": 15, "session": 3, "routine": None,
         "exercise": 902, "repetitions": "6", "weight": "30"}
    )  # fmt: skip
    out = await _import(client, headers, monkeypatch, old)
    assert out["here"] == {"sessions": 3, "sets": 5} and out["measures"] == 4

    def kinds_of(rows):
        return sorted((m["id"], m["name"], sorted(v["value"] for v in m["values"])) for m in rows)

    def sets_of(rows):
        return sorted((s["id"], sorted((x["reps"], x["weight"]) for x in s["sets"])) for s in rows)

    kinds = kinds_of((await client.get(f"{API}/measures", headers=headers)).json())
    assert [k[2] for k in kinds if k[1] == "Taille"] in ([[86], [90, 91]], [[90, 91], [86]])
    before = sets_of(await _sessions(client, headers))

    new = _renumbered(old)
    for path in ("/api/v2/measurement-category/", "/api/v2/workoutsession/"):
        new[path].reverse()
    for refresh in (False, True):
        out = await _import(client, headers, monkeypatch, new, refresh=refresh)
        assert (out["sessions"], out["sets"]) == (0, 0) and out["here"]["sessions"] == 3
        assert kinds_of((await client.get(f"{API}/measures", headers=headers)).json()) == kinds
        assert sets_of(await _sessions(client, headers)) == before


async def test_a_row_on_two_pages_comes_once():
    """The long lists are asked by id (pages of wger's own order, by a date that many rows
    share, can give a row twice or skip one), and a row that comes twice is taken once."""
    asked: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(dict(request.url.params))
        offset = int(request.url.params["offset"])
        rows = [{"id": 1}, {"id": 2}] if offset == 0 else [{"id": 2}, {"id": "a-3"}]
        more = "https://wger.example.be/next" if offset == 0 else None
        return httpx.Response(200, json={"count": 3, "next": more, "results": rows})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        api = wger.Wger(http, "https://wger.example.be", "geheim")
        assert await api.every("/api/v2/workoutlog/") == [{"id": 1}, {"id": 2}, {"id": "a-3"}]
        assert [a.get("ordering") for a in asked] == ["id", "id"]
        asked.clear()
        assert len(await api.pages("/api/v2/routine/")) == 3 and "ordering" not in asked[0]


async def test_two_wgers_stay_apart(client, admin, rt, monkeypatch):
    """A second wger with numbers of its own (an account elsewhere) is no renumbered first one:
    its sessions come next to those that are here."""
    headers, _ = admin
    await _import(client, headers, monkeypatch, _wger())
    other = _wger()
    for s in other["/api/v2/workoutsession/"]:
        s["id"] += 100
    for row in other["/api/v2/workoutlog/"]:
        row["id"], row["session"] = row["id"] + 100, row["session"] + 100
    out = await _import(client, headers, monkeypatch, other)
    assert (out["sessions"], out["sets"]) == (2, 4) and out["here"] == {"sessions": 4, "sets": 8}


# --- a wger in the own network --------------------------------------------------------------


async def test_wger_in_the_own_network_for_everyone(client, admin, settings, rt, monkeypatch):
    """Only an admin may take over from the own network, until an admin names that wger."""
    headers, _ = admin
    async with maker(settings)() as session:
        await create_user(session, "sporter@example.be")
        await session.commit()
    r = await client.post(
        "/api/v1/auth/login", json={"email": "sporter@example.be", "password": PASSWORD}
    )
    user = {"Authorization": f"Bearer {r.json()['access_token']}"}
    monkeypatch.setattr(wger, "transport", lambda: _fake(_wger()))
    lan = {"url": "http://192.168.1.20:8000", "key": "geheim"}

    assert (await client.get(f"{API}/overnemen/wger", headers=user)).json() == {"url": ""}
    r = await client.post(f"{API}/overnemen/wger", json=lan, headers=user)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "workouts_wger"
    assert "eigen netwerk" in r.json()["detail"]["message"]

    r = await client.put(
        "/api/v1/admin/plugins/workouts/options",
        json={"values": {"wger_url": "http://192.168.1.20:8000/"}},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert (await client.get(f"{API}/overnemen/wger", headers=user)).json() == {
        "url": "http://192.168.1.20:8000"
    }
    r = await client.post(f"{API}/overnemen/wger", json=lan, headers=user)
    assert r.status_code == 200, r.text
    assert r.json()["sessions"] == 2
    # Only that wger: another address in the own network is still refused
    other = {"url": "http://192.168.1.21:8000", "key": "geheim"}
    r = await client.post(f"{API}/overnemen/wger", json=other, headers=user)
    assert r.status_code == 422
    # Nutrition follows the same address
    r = await client.get("/api/v1/voeding/overnemen/wger", headers=user)
    assert r.json() == {"url": "http://192.168.1.20:8000"}
