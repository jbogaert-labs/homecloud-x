"""Import from wger (its REST API v2, with the user's own API key).

What comes along:

- **body weight** (`/api/v2/weightentry/`): date, time of day and weight, in the unit of the
  profile (`/api/v2/userprofile/`, kg or lb; we store kg). Several weigh-ins on one day all come
  along. From wger 2.7 on wger keeps body weight as a measurement category of its own; this
  endpoint still serves it, so that category is not imported a second time as a body
  measurement;
- **profile** (`/api/v2/userprofile/`): height, year of birth, sex, kg or lb and the reminders,
  only where the profile here has nothing yet (`_profile`);
- **routines** (`/api/v2/routine/` and `/api/v2/routine/{id}/structure/`, wger 2.3 and later):
  the days with their kind (EMOM, AMRAP, ...) and their exercises, and per exercise the sets,
  repetitions, weight and rest of the first week, the kind of set (warm-up, drop set, ...) and
  the unit of the weight (kg, plates, km/h, mph). Repetitions in another unit keep it ("60 s",
  "3 km"). A rule that adds the same amount every iteration becomes a progression here
  (`progression_of`); other rules are counted (`rules_skipped`) and the first week stays. An
  older wger without routines: no routines then (the rest does come);
- **templates** (the routines wger marks `is_template`, and `/api/v2/templates/`): they become
  own templates, not shared with others;
- **sessions** (`/api/v2/workoutsession/`) and **sets** (`/api/v2/workoutlog/`): per session (or
  per day when a set was logged without a session) one session with the sets, the notes, the
  impression and the day of the routine. A set takes the kind of its entry in the routine;
- **exercises** (`/api/v2/exerciseinfo/{id}/`): only those in a routine or a session. An exercise
  with the name of a standard exercise (or an own one) becomes that one, also when only the
  plural or the punctuation differs ("Chin-ups" is "Chin-up"); otherwise an own exercise with the
  name (Dutch, otherwise English), category, muscles and description from wger;
- **body measurements** (`/api/v2/measurement-category/` and `/api/v2/measurement/`), with the
  time of day, the group a kind belongs to and whether it is drawn as bars;
- **gallery** (`/api/v2/gallery/`): the photos go to Files (Sport/Voortgangsfoto's);
- supersets (several exercises in one slot), RIR and the start and end of a routine.

An id of wger is kept as text (`ref`): wger 2.6 replaced the numbers of sessions, logs,
measurements and everything of nutrition by UUIDs, and other kinds can follow.

`source` counts what wger itself has, to compare after the import (before turning wger off).

Importing again creates no duplicates: sessions remember their session (`wger_id`), routines are
replaced, a weight or measurement at the same day and time overwritten. A session that is
already here keeps what it has, unless `refresh` is asked: then it is written again from wger
(what was changed here in that session is lost), an own exercise from an earlier import becomes
the standard exercise of that name, and an exercise without notes gets its description.

wger 2.6 gave sessions and measurement categories a new id. When the ids here are still the
numbers of before and wger only has the new ones, a session is found again by its start and a
category by its name and unit, so an import after that upgrade creates no duplicates either.

Errors are `WgerError` with a fixed reason; the key never ends up in an error or a log.
"""

from __future__ import annotations

import math
import re
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import case, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import netguard, plugins
from app.models import (
    BodyWeight,
    Setting,
    WorkoutExercise,
    WorkoutMeasure,
    WorkoutMeasureCat,
    WorkoutPhoto,
    WorkoutRoutine,
    WorkoutRoutineItem,
    WorkoutSession,
    WorkoutSet,
)
from app.text import fold
from app.workouts import kinds, standard

TIMEOUT = httpx.Timeout(60.0, connect=8.0)
PAGE = 200
MAX_ROWS = 100_000
LB = 0.45359237
MILE = 1609.344
MAX_REST = 7200  # seconds, as in the API of a set
NOTES = 2000  # characters of a description that become the notes of an exercise
# The profile of Workouts (app/routers/workouts_meer.py): a row of settings per user
PROFILE = "workouts:"
REF = re.compile(r"[A-Za-z0-9_-]+")

# wger: categorieën van oefeningen (Engels) → de onze
CATEGORY = {
    "abs": "buik",
    "arms": "armen",
    "back": "rug",
    "calves": "benen",
    "cardio": "cardio",
    "chest": "borst",
    "legs": "benen",
    "shoulders": "schouders",
}
EQUIPMENT = {
    "barbell": "stang",
    "sz-bar": "stang",
    "dumbbell": "dumbbell",
    "kettlebell": "kettlebell",
    "gym mat": "lichaam",
    "none (bodyweight exercise)": "lichaam",
    "pull-up bar": "lichaam",
    "resistance band": "band",
    "bench": "",
    "incline bench": "",
    "swiss ball": "",
}


PhotoSink = Callable[[str, bytes], Awaitable[uuid.UUID]]
MAX_PHOTO = 40 * 1024 * 1024


class WgerError(Exception):
    """Een vaste reden, nooit de sleutel."""


@dataclass
class Summary:
    version: str = ""
    weights: int = 0
    exercises: int = 0
    routines: int = 0
    sessions: int = 0
    sets: int = 0
    skipped: int = 0
    no_routines: bool = False
    measures: int = 0
    photos: int = 0
    notes: list[str] = field(default_factory=list)
    source: dict[str, int] = field(default_factory=dict)
    # Migration 0086: own templates, sessions written again (`refresh`), own exercises that
    # became a standard one, routine entries with a progression and with rules that have no
    # counterpart here, the fields of the profile that were filled, and what is here from wger
    # in total (sessions and sets, also those of an earlier import)
    templates: int = 0
    refreshed: int = 0
    merged: int = 0
    progressions: int = 0
    rules_skipped: int = 0
    profile: list[str] = field(default_factory=list)
    here: dict[str, int] = field(default_factory=dict)


# wger-spieren (Latijnse naam of name_en) → de onze; de eerste die past, wint
MUSCLE_WORDS: tuple[tuple[str, str], ...] = (
    ("biceps femoris", "hamstrings"),
    ("semitendinosus", "hamstrings"),
    ("hamstring", "hamstrings"),
    ("brachioradialis", "onderarm"),
    ("forearm", "onderarm"),
    ("biceps", "biceps"),
    ("brachialis", "biceps"),
    ("anterior deltoid", "voorste-schouder"),
    ("posterior deltoid", "achterste-schouder"),
    ("deltoid", "zijschouder"),
    ("shoulder", "voorste-schouder"),
    ("serratus", "borst"),
    ("pectoralis", "borst"),
    ("chest", "borst"),
    ("triceps", "triceps"),
    ("obliquus", "schuine-buik"),
    ("oblique", "schuine-buik"),
    ("rectus abdominis", "buik"),
    ("abs", "buik"),
    ("gastrocnemius", "kuiten"),
    ("soleus", "kuiten"),
    ("calves", "kuiten"),
    ("gluteus", "bilspieren"),
    ("glutes", "bilspieren"),
    ("trapezius", "trapezius"),
    ("quadriceps", "quadriceps"),
    ("quads", "quadriceps"),
    ("latissimus", "lats"),
    ("lats", "lats"),
    ("erector", "onderrug"),
    ("lower back", "onderrug"),
    ("adductor", "adductoren"),
)


def muscle_of(m: Any) -> str | None:
    if not isinstance(m, dict):
        return None
    text = f"{m.get('name') or ''} | {m.get('name_en') or ''}".lower()
    for word, ours in MUSCLE_WORDS:
        if word in text:
            return ours
    return None


def muscles_from(rows: Any) -> list[str]:
    out: list[str] = []
    for m in rows if isinstance(rows, list) else []:
        ours = muscle_of(m)
        if ours and ours not in out:
            out.append(ours)
    return out


def check_base(base: str) -> str:
    parts = urlsplit(base.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.query:
        raise WgerError("ongeldig adres van wger")
    out = base.strip().rstrip("/")
    # Wie het adres van de API plakt: dat stuk hoort er niet bij
    for tail in ("/api/v2", "/api"):
        if out.endswith(tail):
            out = out[: -len(tail)]
    return out


# Shown after "wger: " (the error code is workouts_wger or voeding_wger)
LAN = (
    "een wger in het eigen netwerk kan alleen een beheerder overnemen, of iedereen zodra een "
    "beheerder het adres instelt (Beheer → Plugins → Workouts)"
)


def origin(url: str) -> tuple[str, str, int] | None:
    """Scheme, host and port of an address, or None when it is none."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return parts.scheme, parts.hostname.lower(), port or (443 if parts.scheme == "https" else 80)


def configured(state: dict[str, dict[str, Any]]) -> str:
    """The address of wger an admin set for everyone (the option `wger_url` of the plugin
    Workouts or Nutrition), or ""."""
    for plugin_id in ("workouts", "voeding"):
        saved = str(plugins.options_of(state, plugin_id).get("wger_url") or "").strip()
        if saved and origin(saved) is not None:
            return saved
    return ""


def lan_allowed(state: dict[str, dict[str, Any]], url: str) -> bool:
    """Whether an admin named this wger as the one of this server: then every user may take
    over from it, also when it is in the own network. Only that host and port: the import
    follows no redirects and fetches photos from the same host only."""
    mine = origin(url)
    if mine is None:
        return False
    for plugin_id in ("workouts", "voeding"):
        saved = str(plugins.options_of(state, plugin_id).get("wger_url") or "")
        if saved and origin(saved) == mine:
            return True
    return False


def transport() -> httpx.AsyncBaseTransport | None:
    """Tests vervangen deze functie."""
    return None


class NotThere(Exception):
    pass


class Wger:
    def __init__(self, client: httpx.AsyncClient, base: str, key: str):
        self._client = client
        self._base = check_base(base)
        self._key = key

    async def get(self, path: str, **params: Any) -> Any:
        try:
            resp = await self._client.get(
                self._base + path,
                params=params,
                headers={"Authorization": f"Token {self._key}", "Accept": "application/json"},
                timeout=TIMEOUT,
                follow_redirects=False,
            )
        except netguard.Refused as exc:
            raise WgerError(LAN) from exc
        except httpx.TimeoutException as exc:
            raise WgerError("wger antwoordt niet op tijd") from exc
        except httpx.HTTPError as exc:
            raise WgerError("wger is niet bereikbaar") from exc
        if resp.status_code in (401, 403):
            raise WgerError("wger weigert de API-sleutel")
        if resp.status_code == 404:
            raise NotThere(path)
        if resp.status_code >= 300:
            raise WgerError(f"wger gaf HTTP {resp.status_code}")
        try:
            return resp.json()
        except ValueError as exc:
            raise WgerError("geen wger op dit adres (geen JSON)") from exc

    async def image(self, url: str) -> tuple[bytes, str]:
        """Een foto uit de galerij: alleen van de wger zelf (zelfde host), nooit elders."""
        parts = urlsplit(url)
        own = urlsplit(self._base)
        if parts.netloc and parts.netloc != own.netloc:
            raise WgerError("foto op een andere host")
        if not parts.path.startswith("/"):
            raise NotThere(url)
        target = self._base + parts.path
        try:
            async with self._client.stream(
                "GET",
                target,
                headers={"Authorization": f"Token {self._key}"},
                timeout=TIMEOUT,
                follow_redirects=False,
            ) as resp:
                if resp.status_code == 404:
                    raise NotThere(url)
                if resp.status_code >= 300:
                    raise WgerError(f"wger gaf HTTP {resp.status_code}")
                buf = bytearray()
                async for chunk in resp.aiter_bytes():
                    buf += chunk
                    if len(buf) > MAX_PHOTO:
                        raise WgerError("foto te groot")
        except httpx.HTTPError as exc:
            raise WgerError("wger is niet bereikbaar") from exc
        name = parts.path.rsplit("/", 1)[-1] or "foto.jpg"
        return bytes(buf), name

    async def pages(self, path: str, **params: Any) -> list[dict[str, Any]]:
        """Every row of a list, page by page. A row that comes on two pages (the list moved
        between two requests) is taken once."""
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        offset = 0
        while True:
            data = await self.get(path, limit=PAGE, offset=offset, **params)
            if isinstance(data, list):
                return [d for d in data if isinstance(d, dict)]
            if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                raise WgerError("geen wger op dit adres (onverwacht antwoord)")
            rows = [d for d in data["results"] if isinstance(d, dict)]
            for row in rows:
                rid = ref(row.get("id"))
                if rid is None or rid not in seen:
                    out.append(row)
                if rid is not None:
                    seen.add(rid)
            if not data.get("next") or not rows or len(out) >= MAX_ROWS:
                return out
            offset += len(rows)

    async def every(self, path: str) -> list[dict[str, Any]]:
        """A long list that is sorted here anyway, asked by id: wger sorts these by their date,
        which many rows share, and pages of such an order can skip a row or give one twice.
        A wger that does not know the question answers in its own order."""
        return await self.pages(path, ordering="id")


# --- omzetten -------------------------------------------------------------------------------


def num(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(Decimal(str(value)))
    except (InvalidOperation, ValueError):
        return None


def ref(value: Any) -> str | None:
    """An id of wger as text: a number up to wger 2.5, from 2.6 on a UUID for most kinds. Only
    letters, digits, "-" and "_" (it also ends up in an address of the API), at most 60."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and 0 < len(value) <= 60 and REF.fullmatch(value):
        return value
    return None


def parse_day(value: Any) -> date | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def parse_dt(value: Any, tz: ZoneInfo) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        d = parse_day(value)
        return datetime.combine(d, time(12), tz) if d else None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt


def day_time(value: Any, tz: ZoneInfo) -> tuple[date | None, str]:
    """The day and the time of day ("07:30", "" without one) of a weigh-in or a measurement.
    The day is the one wger writes. The time is the local one when that falls on the same day,
    otherwise the one wger writes. Midnight counts as no time: an old wger only kept the day,
    and a newer one gave those entries midnight."""
    d = parse_day(value)
    if d is None or not isinstance(value, str) or len(value) < 16:
        return d, ""
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return d, ""
    if (at.hour, at.minute, at.second) == (0, 0, 0):
        return d, ""
    if at.tzinfo is not None:
        local = at.astimezone(tz)
        if local.date() == d:
            at = local
    return d, f"{at.hour:02d}:{at.minute:02d}"


# wger weight_unit: 1 kg, 2 lb, 3 body weight, 4 plates, 5 km/h, 6 mph
WEIGHT_UNIT = {4: "plates", 5: "kmh", 6: "mph"}


def weight_of(value: float | None, unit: Any, profile_lb: bool) -> tuple[float | None, str]:
    """A weight of wger as (weight, unit here): kg and lb become kg (unit ""), plates and a
    speed keep their number with that unit (app/workouts/kinds.py), body weight has none."""
    if value is None:
        return None, ""
    if unit in (None, 1, "1"):
        return (round(value * LB, 2) if (unit is None and profile_lb) else value), ""
    if unit in (2, "2"):
        return round(value * LB, 2), ""
    if unit_of(unit) in WEIGHT_UNIT:
        return value, WEIGHT_UNIT[unit_of(unit)]
    return None, ""


def kg(value: float | None, unit: Any, profile_lb: bool) -> float | None:
    """A weight of wger in kg, or None when it is no mass (plates, a speed, body weight)."""
    weight, other = weight_of(value, unit, profile_lb)
    return None if other else weight


# wger repetitions_unit: 1 repetitions, 2 until failure, 3 seconds, 4 minutes, 5 miles,
# 6 kilometres, 7 max reps, 8 metres (wger 2.5 and later)
UNTIL_FAILURE = 2
UNIT_TEXT = {3: "s", 4: "min", 5: "mi", 6: "km", 8: "m"}


def unit_of(unit: Any) -> int:
    return int(unit) if str(unit).isdigit() else 1


def kind_of(unit: Any) -> str | None:
    """What a set in this unit records here: "time", "distance" or None (repetitions)."""
    u = unit_of(unit)
    if u in (3, 4):
        return "time"
    if u in (5, 6, 8):
        return "distance"
    return None


def reps_of(value: float | None, unit: Any) -> tuple[int | None, int | None, float | None]:
    """wger repetitions_unit → (repetitions, seconds, metres). A set until failure or of max
    reps keeps the number that was done."""
    if value is None:
        return None, None, None
    u = unit_of(unit)
    if u == 3:
        return None, round(value), None
    if u == 4:
        return None, round(value * 60), None
    if u == 5:
        return None, None, round(value * MILE, 1)
    if u == 6:
        return None, None, round(value * 1000, 1)
    if u == 8:
        return None, None, round(value, 1)
    return round(value), None, None


def reps_text(low: float | None, high: float | None, unit: Any) -> str:
    """The repetitions of a routine entry as text: "8", "8-12", "60 s", "3 km", "AMRAP"."""
    u = unit_of(unit)
    if low is None:
        return "AMRAP" if u == UNTIL_FAILURE else ""
    text = _fmt(low)
    if high is not None and high > low:
        text += f"-{_fmt(high)}"
    if u in UNIT_TEXT:
        text += f" {UNIT_TEXT[u]}"
    return text


def loose(name: str) -> set[str]:
    """The keys an exercise name is recognised by when only the punctuation or the plural
    differs: "Chin-ups", "Chin Up" and "Chin-up" share one."""
    key = "".join(ch for ch in fold(name) if ch.isalnum())
    keys = {key} if key else set()
    for tail in ("s", "es"):
        if key.endswith(tail) and len(key) - len(tail) >= 4:
            keys.add(key[: -len(tail)])
    return keys


def log_order(row: dict[str, Any], tz: ZoneInfo) -> tuple[datetime, int, int, float, float, str]:
    """Sets in the order they were done: by time, then in the order wger made them. Up to wger
    2.5 that is the number of the row. After that it is the moment inside its UUID (version 7,
    to the millisecond): the rest of such an id is random. Rows of one millisecond got their id
    together in the upgrade to 2.6, in the order wger itself lists them: by repetitions, then
    by weight."""
    at = parse_dt(row.get("date"), tz) or datetime.min.replace(tzinfo=UTC)
    rid = row.get("id")
    if isinstance(rid, int) and not isinstance(rid, bool):
        return at, 0, rid, 0.0, 0.0, ""
    text = str(rid or "")
    made = 0
    try:
        made = uuid.UUID(text).int >> 80 if uuid.UUID(text).version == 7 else 0
    except ValueError:
        pass
    return at, 1, made, num(row.get("repetitions")) or 0.0, num(row.get("weight")) or 0.0, text


def first_value(configs: Any) -> float | None:
    """De waarde van de eerste week (de laagste iteratie) uit een lijst configs van wger."""
    if not isinstance(configs, list):
        return None
    rows = [c for c in configs if isinstance(c, dict) and num(c.get("value")) is not None]
    if not rows:
        return None
    rows.sort(key=lambda c: c.get("iteration") or 0)
    return num(rows[0].get("value"))


def _fmt(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:g}"


# --- progression ----------------------------------------------------------------------------

# wger's kinds of days; "enom" is how wger spells EMOM
DAY_TYPE = {
    "enom": "emom",
    "emom": "emom",
    "amrap": "amrap",
    "hiit": "hiit",
    "tabata": "tabata",
    "edt": "edt",
    "rft": "rft",
    "afap": "afap",
}
CONFIGS = ("weight", "repetitions", "set_nr", "rest", "rir")


def cycle_weeks(fit_in_week: bool, days: int) -> int | None:
    """How many weeks one iteration of a routine in wger lasts: its days in a row (rest days
    count), filled up to whole weeks with `fit_in_week`. None when that is no number of weeks."""
    if days <= 0:
        return None
    if fit_in_week:
        return max(1, math.ceil(days / 7))
    return days // 7 if days % 7 == 0 else None


def rule_of(configs: Any) -> tuple[str, float | None, bool]:
    """What the rules of one value of a routine entry do after the first iteration:
    ("none", None, False) nothing, ("step", amount, gated) the same amount more in every
    iteration (gated: only when the logs of the iteration before reached what was planned),
    ("other", None, False) anything else: a percentage, less instead of more, a change in one
    iteration only or from a later iteration on."""
    rows = [c for c in configs if isinstance(c, dict)] if isinstance(configs, list) else []
    later = [c for c in rows if (num(c.get("iteration")) or 1) > 1]
    if not later:
        return "none", None, False
    if len(later) == 1:
        c = later[0]
        step = num(c.get("value"))
        if (
            num(c.get("iteration")) == 2
            and c.get("operation") == "+"
            and c.get("step") == "abs"
            and c.get("repeat") is True
            and step is not None
            and step > 0
        ):
            req = c.get("requirements")
            return "step", step, isinstance(req, dict) and bool(req.get("rules"))
    return "other", None, False


def progression_of(
    entry: dict[str, Any], weeks: int | None, profile_lb: bool
) -> tuple[dict[str, Any] | None, bool]:
    """The rules of a routine entry in wger as a progression here (app/workouts/progress.py),
    and whether the entry has rules that have no counterpart here (the first week stays then).

    - the same weight and/or repetitions more in every iteration, when an iteration is a whole
      number of weeks: "week" (every so many weeks from the start of the routine);
    - the same weight more whenever the planned sets were reached: "linear".
    The top of a range that moves along with its bottom changes nothing here."""
    weight = rule_of(entry.get("weight_configs"))
    reps = rule_of(entry.get("repetitions_configs"))
    rules = {name: rule_of(entry.get(f"{name}_configs")) for name in CONFIGS[2:]}
    rules |= {f"max_{name}": rule_of(entry.get(f"max_{name}_configs")) for name in CONFIGS}
    if weight[0] == reps[0] == "none" and all(r[0] == "none" for r in rules.values()):
        return None, False
    # The top of a range may only do what its bottom does
    tops = (rules.pop("max_weight"), weight), (rules.pop("max_repetitions"), reps)
    plain_rules = (
        weight[0] != "other"
        and reps[0] != "other"
        and all(top[0] == "none" or top == bottom for top, bottom in tops)
        and all(r[0] == "none" for r in rules.values())
    )
    if not plain_rules:
        return None, True
    out: dict[str, Any] = {}
    if weight[0] == "step":
        assert weight[1] is not None
        step, unit = weight_of(weight[1], entry.get("weight_unit"), profile_lb)
        if step is None or not 0 < step <= 100:
            return None, True  # body weight, or more than fits
        out["weight_step"] = round(step, 2)
    if reps[0] == "step":
        assert reps[1] is not None
        whole = float(reps[1]).is_integer() and 1 <= reps[1] <= 20
        if not whole or kind_of(entry.get("repetition_unit")) is not None:
            return None, True  # half a repetition, or seconds and metres
        out["reps_step"] = int(reps[1])
    if weight[2] and reps[0] == "none":
        return {"mode": "linear", **out}, False
    if weight[2] or reps[2] or weeks is None or not 1 <= weeks <= 52:
        return None, True
    return {"mode": "week", "every": weeks, **out}, False


# --- text of an exercise --------------------------------------------------------------------


class _Plain(HTMLParser):
    BLOCK = frozenset({"p", "br", "li", "div", "ul", "ol", "tr", "h1", "h2", "h3", "h4"})
    HIDDEN = frozenset({"script", "style"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in self.HIDDEN:
            self.hidden += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.HIDDEN:
            self.hidden = max(0, self.hidden - 1)
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def plain(text: str) -> str:
    """HTML as plain text: a paragraph or list item per line, no markup."""
    parser = _Plain()
    parser.feed(text)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    return "\n".join(line for line in lines if line)


def description_of(info: dict[str, Any], langs: dict[str, str]) -> str:
    """The description of an exercise in wger as notes: plain text (Dutch, otherwise English,
    otherwise what there is), with the comments wger keeps with it on lines of their own."""
    found: dict[str, str] = {}
    for tr in info.get("translations") or info.get("exercises") or []:
        if not isinstance(tr, dict):
            continue
        lang = langs.get(ref(tr.get("language")) or "", str(tr.get("language")))
        lines = [plain(str(tr.get("description") or ""))]
        notes = tr.get("notes")
        for note in notes if isinstance(notes, list) else []:
            comment = str(note.get("comment") or "").strip() if isinstance(note, dict) else ""
            if comment:
                lines.append(f"- {' '.join(comment.split())}")
        body = "\n".join(line for line in lines if line)
        if body:
            found.setdefault(lang, body)
    return (found.get("nl") or found.get("en") or next(iter(found.values()), ""))[:NOTES]


# --- overnemen ------------------------------------------------------------------------------


class Exercises:
    """Van een oefening in wger naar die van ons (één keer opvragen per oefening)."""

    def __init__(
        self,
        session: AsyncSession,
        owner: uuid.UUID,
        api: Wger,
        langs: dict[str, str],
        *,
        refresh: bool = False,
    ):
        self.session = session
        self.owner = owner
        self.api = api
        self.langs = langs
        self.refresh = refresh
        self.cache: dict[str, uuid.UUID] = {}
        self.by_name: dict[str, uuid.UUID] = {}
        self.by_loose: dict[str, uuid.UUID] = {}
        self.by_wger: dict[str, uuid.UUID] = {}
        # The standard exercises only, and the own ones an import made, for `to_standard`
        self.std_name: dict[str, uuid.UUID] = {}
        self.std_loose: dict[str, uuid.UUID] = {}
        self.imported: dict[uuid.UUID, WorkoutExercise] = {}
        # The unit an exercise has in a routine ("time" or "distance"), for `_kinds`
        self.planned: dict[uuid.UUID, str] = {}
        self.created = 0
        self.merged = 0

    async def load(self) -> None:
        await standard.ensure(self.session)
        rows = (
            await self.session.scalars(
                select(WorkoutExercise).where(
                    (WorkoutExercise.owner_id == self.owner) | WorkoutExercise.owner_id.is_(None)
                )
            )
        ).all()
        # Eigen oefeningen winnen van standaard bij dezelfde naam
        for e in sorted(rows, key=lambda e: e.owner_id is not None):
            for n in (e.name, e.name_en):
                if n:
                    self.by_name[fold(n).strip()] = e.id
                    for key in loose(n):
                        self.by_loose[key] = e.id
                    if e.owner_id is None:
                        self.std_name[fold(n).strip()] = e.id
                        for key in loose(n):
                            self.std_loose[key] = e.id
            if e.wger_id is not None and e.owner_id == self.owner:
                self.by_wger[e.wger_id] = e.id
                self.imported[e.id] = e

    def _named(self, names: list[str | None]) -> uuid.UUID | None:
        """The exercise we already have under one of these names: the exact name first, then
        the name without its punctuation and plural."""
        return _lookup(names, self.by_name, self.by_loose)

    async def to_standard(self) -> None:
        """With `refresh`: an own exercise that an earlier import made although a standard
        exercise goes by that name (since then "Squats" is read as "Squat") becomes the standard
        one. Its sets and routine entries move over and the own exercise goes. One the user
        wrote notes for stays as it is."""
        for e in list(self.imported.values()):
            if (e.notes or "").strip():
                continue
            target = _lookup([e.name, e.name_en], self.std_name, self.std_loose)
            if target is None:
                continue
            for model in (WorkoutSet, WorkoutRoutineItem):
                await self.session.execute(
                    update(model)
                    .where(model.exercise_id == e.id)
                    .values(exercise_id=target)
                    .execution_options(synchronize_session=False)
                )
            for table in (self.by_name, self.by_loose):
                for key in [k for k, v in table.items() if v == e.id]:
                    table[key] = target
            self.by_wger.pop(e.wger_id or "", None)
            del self.imported[e.id]
            await self.session.delete(e)
            self.merged += 1
        await self.session.flush()

    async def _info(self, wger_id: str) -> dict[str, Any]:
        try:
            info = await self.api.get(f"/api/v2/exerciseinfo/{wger_id}/")
        except NotThere:
            return {}
        return info if isinstance(info, dict) else {}

    async def get(self, wger_id: str) -> uuid.UUID:
        if wger_id in self.cache:
            return self.cache[wger_id]
        if wger_id in self.by_wger:
            found = self.by_wger[wger_id]
            self.cache[wger_id] = found
            row = self.imported.get(found)
            if self.refresh and row is not None and not (row.notes or "").strip():
                row.notes = description_of(await self._info(wger_id), self.langs)
            return found
        names: dict[str, str] = {}
        cat = ""
        equipment = ""
        info = await self._info(wger_id)
        for tr in info.get("translations") or info.get("exercises") or []:
            if isinstance(tr, dict) and tr.get("name"):
                lang = self.langs.get(ref(tr.get("language")) or "", str(tr.get("language")))
                names.setdefault(lang, str(tr["name"]).strip())
        if not names and info.get("name"):
            names["en"] = str(info["name"]).strip()
        c = info.get("category")
        if isinstance(c, dict):
            cat = CATEGORY.get(str(c.get("name", "")).lower(), "")
        eq = info.get("equipment")
        if isinstance(eq, list) and eq and isinstance(eq[0], dict):
            equipment = EQUIPMENT.get(str(eq[0].get("name", "")).lower(), "")
        prim = muscles_from(info.get("muscles"))
        sec = [m for m in muscles_from(info.get("muscles_secondary")) if m not in prim]
        nl = names.get("nl")
        en = names.get("en")
        name = (nl or en or next(iter(names.values()), "") or f"wger-oefening {wger_id}")[:120]
        found_id = self._named([nl, en])
        if found_id is not None:
            self.cache[wger_id] = found_id
            return found_id
        ex = WorkoutExercise(
            owner_id=self.owner,
            name=name,
            name_en=(en or "")[:120] if en != name else "",
            category=cat or "overig",
            equipment=equipment,
            kind="weight",
            notes=description_of(info, self.langs),
            wger_id=wger_id,
            muscles=prim,
            muscles2=sec,
            aliases="",
        )
        self.session.add(ex)
        await self.session.flush()
        self.created += 1
        self.cache[wger_id] = ex.id
        self.by_name[fold(name).strip()] = ex.id
        for key in loose(name):
            self.by_loose.setdefault(key, ex.id)
        return ex.id


def _lookup(
    names: list[str | None], exact: dict[str, uuid.UUID], by_loose: dict[str, uuid.UUID]
) -> uuid.UUID | None:
    for n in names:
        if n and fold(n).strip() in exact:
            return exact[fold(n).strip()]
    for n in names:
        for key in loose(n) if n else ():
            if key in by_loose:
                return by_loose[key]
    return None


class _Days:
    """The rows per (key, day, time): the body weights of a user (key: the user) or the values
    of the measurement kinds (key: the kind).

    An earlier import kept one value per day, without a time. Such a row becomes the entry of
    wger with a time: when wger has only that one on the day, or one with the same value. New
    rows are added after the changed ones are written (`flush`): the place of a row that got a
    time can be taken again by a new one."""

    def __init__(self, session: AsyncSession, rows: Any, key: Callable[[Any], uuid.UUID]):
        self.session = session
        self.have: dict[tuple[uuid.UUID, date, str], Any] = {
            (key(r), r.day, r.time or ""): r for r in rows
        }
        self.new: list[Any] = []
        self.written: set[int] = set()

    def find(
        self, key: uuid.UUID, d: date, t: str, alone: bool, same: Callable[[Any], bool]
    ) -> Any | None:
        row = self.have.get((key, d, t))
        if row is None and t:
            old = self.have.get((key, d, ""))
            if old is not None and id(old) not in self.written and (alone or same(old)):
                del self.have[(key, d, "")]
                old.time = t
                self.have[(key, d, t)] = row = old
        return row

    def put(self, key: uuid.UUID, d: date, t: str, row: Any) -> None:
        if self.have.get((key, d, t)) is not row:
            self.have[(key, d, t)] = row
            self.new.append(row)
        self.written.add(id(row))

    async def flush(self) -> None:
        await self.session.flush()
        self.session.add_all(self.new)
        self.new = []


def _weigh(days: _Days, owner: uuid.UUID, d: date, t: str, weight: float, alone: bool) -> None:
    row = days.find(owner, d, t, alone, lambda r: abs(r.weight - weight) < 0.005)
    if row is None:
        row = BodyWeight(owner_id=owner, day=d, time=t, weight=weight, note="")
    row.weight = weight
    days.put(owner, d, t, row)


async def _user_profile(api: Wger) -> dict[str, Any]:
    try:
        prof = await api.get("/api/v2/userprofile/")
    except NotThere:
        return {}
    if isinstance(prof, dict) and isinstance(prof.get("results"), list):
        prof = prof["results"][0] if prof["results"] else {}
    return prof if isinstance(prof, dict) else {}


async def _profile(session: AsyncSession, owner: uuid.UUID, prof: dict[str, Any]) -> list[str]:
    """What the profile here does not have yet comes from wger: height, year of birth and sex
    where they are empty; kg or lb and the reminders only while the profile here was never
    saved with them (off is a choice too). wger sent its reminders by e-mail, here they come
    through the notification centre (app/workouts/reminders.py). Returns what was filled."""
    row = await session.get(Setting, f"{PROFILE}{owner}")
    saved = dict(row.value) if row is not None and isinstance(row.value, dict) else {}
    got: list[str] = []

    def take(key: str, value: Any, name: str, *, unsaved: bool = False) -> None:
        free = key not in saved if unsaved else saved.get(key) in (None, "")
        if value is not None and free:
            saved[key] = value
            got.append(name)

    height = num(prof.get("height"))
    filled = height is not None
    take("height_cm", height if height is not None and 50 <= height <= 260 else None, "height")
    born = parse_day(prof.get("birthdate"))
    age = num(prof.get("age"))
    year = born.year if born else None
    if year is None and age is not None and 0 < age < 130:
        year = datetime.now(UTC).year - int(age)
    filled = filled or year is not None
    take("birth_year", year if year is not None and 1900 <= year <= 2100 else None, "birth_year")
    # wger starts every profile as a man: only believe it in a profile that was filled in
    sex = {"1": "m", "2": "v"}.get(str(prof.get("gender") or "")) if filled else None
    take("sex", sex, "sex")
    if str(prof.get("weight_unit", "kg")).lower() == "lb":
        take("unit", "lb", "unit", unsaved=True)
    days = num(prof.get("num_days_weight_reminder"))
    if days is not None and 1 <= days <= 365:
        take("remind_weigh_days", int(days), "remind_weigh", unsaved=True)
    days = num(prof.get("workout_reminder"))
    if prof.get("workout_reminder_active") is True and days is not None and 1 <= days <= 60:
        take("remind_routine_days", int(days), "remind_routine", unsaved=True)
    if got:
        if row is None:
            session.add(Setting(key=f"{PROFILE}{owner}", value=saved))
        else:
            row.value = saved
    return got


async def take_over(
    session: AsyncSession,
    owner: uuid.UUID,
    base: str,
    key: str,
    tz: ZoneInfo,
    photo: PhotoSink | None = None,
    *,
    allow_lan: bool,
    refresh: bool = False,
) -> Summary:
    """photo: bewaart een foto uit de galerij (naam, bytes) en geeft het id van het bestand.
    allow_lan: a wger in the own network: for an admin, and for everyone when an admin named
    that wger (`lan_allowed`, app/netguard.py).
    refresh: also write the sessions of an earlier import again, and tidy its exercises."""
    if not key.strip():
        raise WgerError("geen API-sleutel")
    out = Summary()
    async with httpx.AsyncClient(
        transport=transport() or netguard.transport(allow_lan),
        event_hooks=netguard.hooks(allow_lan),
    ) as client:
        api = Wger(client, base, key.strip())
        try:
            ver = await api.get("/api/v2/version/")
            out.version = str(ver)[:40] if isinstance(ver, str | int | float) else ""
        except NotThere:
            pass  # een oudere wger kent dit niet

        prof = await _user_profile(api)
        profile_lb = str(prof.get("weight_unit", "kg")).lower() == "lb"
        out.profile = await _profile(session, owner, prof)

        langs: dict[str, str] = {}
        try:
            for lang in await api.pages("/api/v2/language/"):
                lid = ref(lang.get("id"))
                if lid is not None:
                    langs[lid] = str(lang.get("short_name", ""))
        except NotThere:
            pass

        # Lichaamsgewicht
        weights_endpoint = True
        try:
            entries = await api.every("/api/v2/weightentry/")
        except NotThere:
            entries = []
            weights_endpoint = False
        weights = _Days(
            session,
            (await session.scalars(select(BodyWeight).where(BodyWeight.owner_id == owner))).all(),
            lambda w: w.owner_id,
        )
        out.source["weights"] = len(entries)
        # The oldest first: of two at the same day and minute the last one stays
        entries.sort(key=lambda e: parse_dt(e.get("date"), tz) or datetime.min.replace(tzinfo=UTC))
        per_day = Counter(parse_day(e.get("date")) for e in entries)
        for e in entries:
            d, t = day_time(e.get("date"), tz)
            w = num(e.get("weight"))
            if d is None or w is None or w <= 0:
                out.skipped += 1
                continue
            _weigh(weights, owner, d, t, round(w * LB, 2) if profile_lb else w, per_day[d] == 1)

        ex = Exercises(session, owner, api, langs, refresh=refresh)
        await ex.load()
        if refresh:
            await ex.to_standard()
        routine_ids, day_names, entry_types = await _routines(
            session, owner, api, out, ex, profile_lb
        )
        await _sessions(
            session,
            owner,
            api,
            out,
            ex,
            tz,
            profile_lb,
            routine_ids,
            day_names,
            entry_types,
            refresh,
        )
        out.exercises = ex.created
        out.merged = ex.merged
        await _kinds(session, owner, ex.planned)
        await _measures(
            session, owner, api, out, tz, None if weights_endpoint else weights, profile_lb, refresh
        )
        await weights.flush()
        out.weights = len(weights.written)
        if photo is not None:
            await _gallery(session, owner, api, out, photo)
        await session.flush()
        from_wger = select(WorkoutSession.id).where(
            WorkoutSession.owner_id == owner, WorkoutSession.wger_id.is_not(None)
        )
        out.here = {
            "sessions": await session.scalar(select(func.count()).select_from(from_wger.subquery()))
            or 0,
            "sets": await session.scalar(
                select(func.count())
                .select_from(WorkoutSet)
                .where(WorkoutSet.session_id.in_(from_wger))
            )
            or 0,
        }
    await session.commit()
    return out


def _label(name: str, used: set[str]) -> str:
    """The name of a day, with a number behind it when the routine has that name already."""
    label = name[:60]
    n = 2
    while label in used:
        label = f"{name[:56]} {n}"
        n += 1
    used.add(label)
    return label


async def _routines(
    session: AsyncSession,
    owner: uuid.UUID,
    api: Wger,
    out: Summary,
    ex: Exercises,
    profile_lb: bool,
) -> tuple[dict[str, uuid.UUID], dict[str, str], dict[str, str]]:
    """The routines and the templates. Returns the routine here per routine of wger, the name
    here per day of wger and the kind of set per routine entry of wger (for the sessions)."""
    routine_ids: dict[str, uuid.UUID] = {}
    day_names: dict[str, str] = {}
    entry_types: dict[str, str] = {}
    try:
        routines = await api.pages("/api/v2/routine/")
    except NotThere:
        routines = []
        out.no_routines = True
    # wger lists the templates with the routines; one that keeps them apart has them here
    listed = {rid for r in routines if (rid := ref(r.get("id"))) is not None}
    try:
        for r in [] if out.no_routines else await api.pages("/api/v2/templates/"):
            rid = ref(r.get("id"))
            if rid is not None and rid not in listed:
                listed.add(rid)
                routines.append({**r, "is_template": True})
    except NotThere:
        pass
    for r in routines:
        rid = ref(r.get("id"))
        if rid is None:
            continue
        template = bool(r.get("is_template"))
        counted = "templates" if template else "routines"
        out.source[counted] = out.source.get(counted, 0) + 1
        try:
            struct = await api.get(f"/api/v2/routine/{rid}/structure/")
        except NotThere:
            struct = {}
        mine = await session.scalar(
            select(WorkoutRoutine).where(
                WorkoutRoutine.owner_id == owner, WorkoutRoutine.wger_id == rid
            )
        )
        if mine is None:
            mine = WorkoutRoutine(owner_id=owner, wger_id=rid, archived=False, shared=False)
            session.add(mine)
        mine.name = (str(r.get("name") or "") or f"Schema {rid}")[:100]
        mine.description = str(r.get("description") or "")
        mine.start = parse_day(r.get("start"))
        mine.end = parse_day(r.get("end"))
        if mine.start and mine.end and mine.end < mine.start:
            mine.end = None
        mine.is_template = template
        mine.updated_at = datetime.now(UTC)
        await session.flush()
        await session.execute(
            delete(WorkoutRoutineItem).where(WorkoutRoutineItem.routine_id == mine.id)
        )
        pos = 0
        letters = 0
        found = struct.get("days") if isinstance(struct, dict) else None
        days = [d for d in found if isinstance(d, dict)] if isinstance(found, list) else []
        weeks = cycle_weeks(bool(r.get("fit_in_week")), len(days))
        labels: set[str] = set()
        used: set[str] = set()
        types: dict[str, str] = {}
        for di, day in enumerate(days):
            if day.get("is_rest"):
                continue
            label = _label(str(day.get("name") or "") or f"Dag {di + 1}", labels)
            day_id = ref(day.get("id"))
            if day_id is not None:
                day_names[day_id] = label
            day_type = DAY_TYPE.get(str(day.get("type") or "").lower())
            if day_type:
                types[label] = day_type
            for slot in day.get("slots") or []:
                entries = (slot.get("entries") if isinstance(slot, dict) else None) or []
                superset = ""
                if len(entries) > 1:
                    letters += 1
                    superset = chr(ord("A") + (letters - 1) % 26)
                for entry in entries:
                    eid = ref(entry.get("exercise")) if isinstance(entry, dict) else None
                    if eid is None:
                        continue
                    unit = entry.get("repetition_unit")
                    sets = first_value(entry.get("set_nr_configs"))
                    weight, weight_unit = weight_of(
                        first_value(entry.get("weight_configs")),
                        entry.get("weight_unit"),
                        profile_lb,
                    )
                    rest = first_value(entry.get("rest_configs"))
                    exercise_id = await ex.get(eid)
                    kind = kind_of(unit)
                    if kind is not None:
                        ex.planned.setdefault(exercise_id, kind)
                    used.add(label)
                    set_type = kinds.set_type(str(entry.get("type") or "").lower())
                    entry_id = ref(entry.get("id"))
                    if entry_id is not None:
                        entry_types[entry_id] = set_type
                    progression, lost = progression_of(entry, weeks, profile_lb)
                    out.progressions += progression is not None
                    out.rules_skipped += lost
                    session.add(
                        WorkoutRoutineItem(
                            routine_id=mine.id,
                            day=label,
                            position=pos,
                            exercise_id=exercise_id,
                            sets=max(1, min(20, int(sets or 1))),
                            reps=reps_text(
                                first_value(entry.get("repetitions_configs")),
                                first_value(entry.get("max_repetitions_configs")),
                                unit,
                            )[:20],
                            weight=weight,
                            rest_s=int(rest) if rest else None,
                            note=str(entry.get("comment") or "")[:300],
                            superset=superset,
                            rir=first_value(entry.get("rir_configs")),
                            progression=progression,
                            set_type=set_type,
                            weight_unit=weight_unit,
                        )
                    )
                    pos += 1
        mine.day_types = kinds.day_types(types, used)
        if template:
            out.templates += 1
        else:
            routine_ids[rid] = mine.id
            out.routines += 1
    return routine_ids, day_names, entry_types


def _utc(at: datetime) -> datetime:
    """A moment from the database as UTC, to the second (SQLite gives it back without a zone)."""
    at = at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)
    return at.replace(microsecond=0)


def _number(key: str) -> bool:
    """An id from before wger 2.6, kept here as "s:12" (a session) or "12" (a category)."""
    return key.removeprefix("s:").isdigit()


async def _sessions(
    session: AsyncSession,
    owner: uuid.UUID,
    api: Wger,
    out: Summary,
    ex: Exercises,
    tz: ZoneInfo,
    profile_lb: bool,
    routine_ids: dict[str, uuid.UUID],
    day_names: dict[str, str],
    entry_types: dict[str, str],
    refresh: bool,
) -> None:
    try:
        found = await api.every("/api/v2/workoutsession/")
    except NotThere:
        found = []
    sessions = {sid: s for s in found if (sid := ref(s.get("id"))) is not None}
    try:
        logs = await api.every("/api/v2/workoutlog/")
    except NotThere:
        logs = []
    out.source["sessions"] = len(sessions)
    out.source["sets"] = len(logs)
    groups: dict[str, list[dict[str, Any]]] = {}
    for log in logs:
        sid = ref(log.get("session"))
        d = parse_day(log.get("date"))
        if sid is not None:
            k = f"s:{sid}"
        elif d is not None:
            k = f"d:{d.isoformat()}"
        else:
            out.skipped += 1
            continue
        groups.setdefault(k, []).append(log)
    # Sessies zonder sets (alleen een notitie) komen ook mee
    for sid in sessions:
        groups.setdefault(f"s:{sid}", [])
    known = {
        ws.wger_id: ws
        for ws in (
            await session.scalars(
                select(WorkoutSession).where(
                    WorkoutSession.owner_id == owner, WorkoutSession.wger_id.is_not(None)
                )
            )
        ).all()
        if ws.wger_id is not None
    }
    # wger 2.6 gave every session a new id. The sessions here that still carry a number while
    # wger has no number left are found again by their start: as it is kept now (UTC) and as
    # SQLite kept it before (the local time, read back as UTC)
    current = {k[:60] for k in groups}
    renumbered: dict[datetime, list[WorkoutSession]] = {}
    if not any(_number(k) for k in current if k.startswith("s:")):
        for wid, ws in known.items():
            if wid.startswith("s:") and _number(wid) and wid not in current:
                renumbered.setdefault(_utc(ws.started_at), []).append(ws)
    for k, rows in groups.items():
        s = sessions.get(k[2:]) if k.startswith("s:") else None
        start = None
        end = None
        if isinstance(s, dict):
            start = parse_dt(s.get("datetime_start"), tz)
            end = parse_dt(s.get("datetime_end"), tz)
            if start is None and parse_day(s.get("date")):
                d = parse_day(s.get("date"))
                assert d is not None
                start = _at(d, s.get("time_start"), tz)
                end = _at(d, s.get("time_end"), tz) if s.get("time_end") else None
        if start is None and rows:
            start = min(
                (parse_dt(r.get("date"), tz) for r in rows if parse_dt(r.get("date"), tz)),
                default=None,
            )
        if start is None and k.startswith("d:"):
            start = datetime.combine(date.fromisoformat(k[2:]), time(12), tz)
        if start is None:
            out.skipped += 1
            continue
        routine = ref(s.get("routine")) if isinstance(s, dict) else None
        ws = known.get(k[:60])
        if ws is None and k.startswith("s:"):
            for at in (_utc(start), start.replace(tzinfo=UTC, microsecond=0)):
                same = renumbered.get(at)
                if same:
                    # Two sessions that start together are of two routines in wger
                    its = routine_ids.get(routine) if routine else None
                    ws = next((x for x in same if x.routine_id == its), same[0])
                    same.remove(ws)
                    ws.wger_id = k[:60]
                    break
        if ws is not None and not refresh:
            continue
        if not rows and not (isinstance(s, dict) and s.get("notes")):
            continue
        impression = None
        if isinstance(s, dict) and str(s.get("impression", "")).isdigit():
            impression = max(1, min(3, int(s["impression"])))
        day_ref = ref(s.get("day")) if isinstance(s, dict) else None
        # As UTC: SQLite keeps the numbers of a time as they are, without its zone
        values: dict[str, Any] = {
            "routine_id": routine_ids.get(routine) if routine else None,
            "day": day_names.get(day_ref, "") if day_ref else "",
            "started_at": start.astimezone(UTC),
            "ended_at": end.astimezone(UTC) if end and end >= start else None,
            "notes": str(s.get("notes") or "") if isinstance(s, dict) else "",
            "impression": impression,
        }
        fresh = ws is None
        if ws is None:
            ws = WorkoutSession(owner_id=owner, name="", wger_id=k[:60], **values)
            session.add(ws)
            await session.flush()
        else:
            # `refresh`: the session as wger has it now; the name given here stays
            for name, value in values.items():
                setattr(ws, name, value)
            await session.execute(delete(WorkoutSet).where(WorkoutSet.session_id == ws.id))
            out.refreshed += 1
        rows.sort(key=lambda r: log_order(r, tz))
        for pos, r in enumerate(rows):
            eid = ref(r.get("exercise"))
            if eid is None:
                out.skipped += 1
                continue
            unit = r.get("repetitions_unit")
            reps, secs, dist = reps_of(num(r.get("repetitions")), unit)
            rir = num(r.get("rir"))
            if rir is None and reps is not None and unit_of(unit) == UNTIL_FAILURE:
                rir = 0.0  # until failure: nothing left in reserve
            rest = num(r.get("rest"))
            weight, weight_unit = weight_of(num(r.get("weight")), r.get("weight_unit"), profile_lb)
            session.add(
                WorkoutSet(
                    session_id=ws.id,
                    exercise_id=await ex.get(eid),
                    position=pos,
                    reps=reps,
                    weight=weight,
                    seconds=secs,
                    distance=dist,
                    rir=rir,
                    done=True,
                    note=str(r.get("notes") or "")[:200],
                    rest_s=round(rest) if rest is not None and 0 < rest <= MAX_REST else None,
                    # A set is of the kind of its entry in the routine (a warm-up, a drop set)
                    set_type=entry_types.get(ref(r.get("slot_entry")) or "", ""),
                    weight_unit=weight_unit,
                )
            )
            out.sets += fresh
        out.sessions += fresh


async def _kinds(session: AsyncSession, owner: uuid.UUID, planned: dict[uuid.UUID, str]) -> None:
    """An exercise that came from wger starts as "weight". The session screen shows a set by the
    kind of its exercise, so one that is only ever logged in seconds or metres would show empty
    sets: it becomes "time" or "distance". A speed (km/h) with it is no weight. Without any set,
    its unit in a routine decides."""
    own = {
        e.id: e
        for e in (
            await session.scalars(
                select(WorkoutExercise).where(
                    WorkoutExercise.owner_id == owner,
                    WorkoutExercise.wger_id.is_not(None),
                    WorkoutExercise.kind == "weight",
                )
            )
        ).all()
    }
    if not own:
        return
    used = await session.execute(
        select(
            WorkoutSet.exercise_id,
            func.count(WorkoutSet.reps),
            func.count(case((WorkoutSet.weight_unit == "", WorkoutSet.weight))),
            func.count(WorkoutSet.seconds),
            func.count(WorkoutSet.distance),
        )
        .where(WorkoutSet.exercise_id.in_(list(own)))
        .group_by(WorkoutSet.exercise_id)
    )
    logged: set[uuid.UUID] = set()
    for ex_id, reps, weight, seconds, distance in used.all():
        logged.add(ex_id)
        if reps or weight:
            continue
        if seconds and seconds >= distance:
            own[ex_id].kind = "time"
        elif distance:
            own[ex_id].kind = "distance"
    for ex_id, kind in planned.items():
        if ex_id in own and ex_id not in logged:
            own[ex_id].kind = kind


def _body_weight(cat: dict[str, Any]) -> bool:
    """wger 2.7 and later: the category wger keeps the body weight in."""
    return cat.get("metric_type") == "body_weight" and cat.get("is_official", True) is not False


def _calculated(cat: dict[str, Any]) -> bool:
    """wger 2.7 and later: a category wger calculates (BMI, 1RM), without values of its own."""
    return str(cat.get("dynamic_type") or "NONE").upper() != "NONE"


# The kinds wger adds up per day (steps, energy, distance, the parts of a night): bars
TOTALS = ("steps", "energy", "distance", "sleep")


def _chart(cat: dict[str, Any]) -> str:
    """ "bar" when wger draws this category as bars: the choice of the user, otherwise bars for
    what is a total per day."""
    chosen = str(cat.get("chart_type") or "").lower()
    if chosen:
        return "bar" if chosen == "bar" else ""
    metric = str(cat.get("metric_type") or "").lower()
    return "bar" if metric.startswith(TOTALS) else ""


async def _measures(
    session: AsyncSession,
    owner: uuid.UUID,
    api: Wger,
    out: Summary,
    tz: ZoneInfo,
    weights: _Days | None,
    profile_lb: bool,
    refresh: bool,
) -> None:
    """weights: the body weights when this wger has no `/weightentry/`, otherwise None. Only
    then the values of its body-weight category become body weight here."""
    try:
        cats = await api.pages("/api/v2/measurement-category/")
        rows = await api.every("/api/v2/measurement/")
    except NotThere:
        return
    # The oldest first: of two values at the same day and minute the last one stays
    rows.sort(key=lambda r: parse_dt(r.get("date"), tz) or datetime.min.replace(tzinfo=UTC))
    names = {cid: str(c.get("name") or "") for c in cats if (cid := ref(c.get("id")))}
    groups = {pid for c in cats if (pid := ref(c.get("parent")))}
    filled = {cid for r in rows if (cid := ref(r.get("category")))}
    body = {cid: c for c in cats if (cid := ref(c.get("id"))) and _body_weight(c)}
    if weights is not None:
        mine_rows = [r for r in rows if ref(r.get("category")) in body]
        per_day = Counter(parse_day(r.get("date")) for r in mine_rows)
        for row in mine_rows:
            cat_row = body[ref(row.get("category")) or ""]
            d, t = day_time(row.get("date"), tz)
            v = num(row.get("value"))
            out.source["weights"] = out.source.get("weights", 0) + 1
            if d is None or v is None or v <= 0:
                out.skipped += 1
                continue
            extra = row.get("extra_data")
            unit = (extra.get("unit") if isinstance(extra, dict) else None) or cat_row.get("unit")
            lb = str(unit).lower() == "lb" if unit else profile_lb
            _weigh(weights, owner, d, t, round(v * LB, 2) if lb else v, per_day[d] == 1)
    rows = [r for r in rows if ref(r.get("category")) not in body]
    out.source["measures"] = len(rows)
    here = (
        await session.scalars(select(WorkoutMeasureCat).where(WorkoutMeasureCat.owner_id == owner))
    ).all()
    mine = {c.wger_id: c for c in here if c.wger_id is not None}
    # A group (blood pressure, sleep) only holds its parts; wger calculates a BMI or 1RM
    wanted = [
        (cid, c)
        for c in cats
        if (cid := ref(c.get("id"))) is not None
        and cid not in body
        and (cid in filled or not (cid in groups or _calculated(c)))
    ]

    def named(c: dict[str, Any], cid: str) -> tuple[str, str]:
        return str(c.get("name") or "") or f"Maat {cid}", names.get(ref(c.get("parent")) or "", "")

    # wger 2.6 gave every category a new id: one that still carries a number here while wger
    # has no number left is found again by its name (as an earlier import wrote it) and unit
    if not any(cid.isdigit() for cid, _ in wanted):
        old: dict[tuple[str, str], list[WorkoutMeasureCat]] = {}
        for wid in sorted((x for x in mine if x.isdigit()), key=int):
            old.setdefault((fold(mine[wid].name).strip(), mine[wid].unit), []).append(mine[wid])
        # Of two kinds with one name and unit, the one whose values are most alike
        twins = [c.id for same in old.values() if len(same) > 1 for c in same]
        held: dict[uuid.UUID, set[tuple[date | None, float | None]]] = {}
        theirs: dict[str, set[tuple[date | None, float | None]]] = {}
        if twins:
            for cat_id, d, v in (
                await session.execute(
                    select(WorkoutMeasure.cat_id, WorkoutMeasure.day, WorkoutMeasure.value).where(
                        WorkoutMeasure.cat_id.in_(twins)
                    )
                )
            ).all():
                held.setdefault(cat_id, set()).add((d, v))
            for r in rows:
                value = (parse_day(r.get("date")), num(r.get("value")))
                theirs.setdefault(ref(r.get("category")) or "", set()).add(value)
        for cid, c in wanted:
            name, group = named(c, cid)
            unit = str(c.get("unit") or "")[:12]
            for text in ([f"{group}: {name}"] if group else []) + [name]:
                same = old.get((fold(text[:60]).strip(), unit))
                if same:
                    alike = theirs.get(cid, set())
                    found = max(same, key=lambda k: len(held.get(k.id, set()) & alike))
                    same.remove(found)
                    if found.wger_id is not None:
                        del mine[found.wger_id]
                    found.wger_id = cid
                    mine[cid] = found
                    break
    pos = max((c.position for c in here), default=-1) + 1
    for cid, c in wanted:
        fresh = cid not in mine
        if fresh:
            mine[cid] = WorkoutMeasureCat(owner_id=owner, wger_id=cid, position=pos)
            session.add(mine[cid])
            pos += 1
        name, group = named(c, cid)
        mine[cid].name = name[:60]
        mine[cid].unit = str(c.get("unit") or "")[:12]
        mine[cid].group_name = group[:60]
        if fresh or refresh:
            mine[cid].chart = _chart(c)
    if refresh:
        # The kinds from wger in the order of wger, on the places they have together
        again = [mine[cid] for cid, _ in wanted]
        for cat, place in zip(again, sorted(c.position for c in again), strict=True):
            cat.position = place
    await session.flush()
    days = _Days(
        session,
        (
            await session.scalars(
                select(WorkoutMeasure).where(
                    WorkoutMeasure.cat_id.in_([c.id for c in mine.values()])
                )
            )
        ).all(),
        lambda m: m.cat_id,
    )
    per_cat_day = Counter((ref(r.get("category")), parse_day(r.get("date"))) for r in rows)
    for row in rows:
        cid = ref(row.get("category"))
        cat = mine.get(cid or "")
        d, t = day_time(row.get("date"), tz)
        v = num(row.get("value"))
        if cat is None or d is None or v is None:
            out.skipped += 1
            continue
        value = v
        m = days.find(
            cat.id, d, t, per_cat_day[(cid, d)] == 1, lambda r, value=value: r.value == value
        )
        if m is None:
            m = WorkoutMeasure(cat_id=cat.id, day=d, time=t, value=v, note="")
        m.value = v
        m.note = str(row.get("notes") or "")[:200]
        days.put(cat.id, d, t, m)
    await days.flush()
    out.measures = len(days.written)


async def _gallery(
    session: AsyncSession, owner: uuid.UUID, api: Wger, out: Summary, photo: PhotoSink
) -> None:
    try:
        rows = await api.pages("/api/v2/gallery/")
    except NotThere:
        return
    out.source["photos"] = len(rows)
    known = set(
        (
            await session.scalars(
                select(WorkoutPhoto.wger_id).where(
                    WorkoutPhoto.owner_id == owner, WorkoutPhoto.wger_id.is_not(None)
                )
            )
        ).all()
    )
    for row in rows:
        gid = ref(row.get("id"))
        d = parse_day(row.get("date"))
        if gid is None or d is None:
            out.skipped += 1
            continue
        if gid in known:
            out.photos += 1
            continue
        try:
            data, name = await api.image(str(row.get("image") or ""))
        except (NotThere, WgerError):
            out.skipped += 1
            continue
        node_id = await photo(f"{d.isoformat()} {name}"[:200], data)
        session.add(
            WorkoutPhoto(
                owner_id=owner,
                node_id=node_id,
                day=d,
                note=str(row.get("description") or "")[:300],
                wger_id=gid,
            )
        )
        await session.flush()
        out.photos += 1


def _at(d: date, t: Any, tz: ZoneInfo) -> datetime:
    if isinstance(t, str) and len(t) >= 5:
        try:
            return datetime.combine(d, time.fromisoformat(t[:8]), tz)
        except ValueError:
            pass
    return datetime.combine(d, time(12), tz)
