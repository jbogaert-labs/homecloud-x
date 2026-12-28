"""The kinds of sets and days, and the units of a weight (migration 0086), as wger has them.

- set type: what a set is. "" is a normal set. A warm-up set counts for no record, volume,
  statistic or progression; the other kinds count like a normal set.
- day type: how a day of a routine is trained (a label with an explanation in the web app, as
  in wger; the sets are logged as on any other day).
- weight unit: "" is kg (shown in the unit of the user, kg or lb). "plates" (the number of
  plates on a machine), "kmh" and "mph" (the speed of a treadmill) hold the plain number: such
  a weight is no mass, so it counts for no record, estimated maximum or volume.
"""

from __future__ import annotations

from typing import Any

SET_TYPES = ("warmup", "dropset", "myo", "partial", "forced", "tut", "iso", "jump")
DAY_TYPES = ("emom", "amrap", "hiit", "tabata", "edt", "rft", "afap")
WEIGHT_UNITS = ("plates", "kmh", "mph")
WARMUP = "warmup"


def set_type(value: Any) -> str:
    return value if value in SET_TYPES else ""


def weight_unit(value: Any) -> str:
    return value if value in WEIGHT_UNITS else ""


def day_types(value: Any, days: set[str]) -> dict[str, str]:
    """The valid part of {day: type}: only days of the routine, only known types."""
    if not isinstance(value, dict):
        return {}
    out: dict[str, str] = {}
    for day, kind in list(value.items())[:50]:
        if isinstance(day, str) and day.strip() in days and kind in DAY_TYPES:
            out[day.strip()] = kind
    return out


def counts(s: Any) -> bool:
    """Whether a set counts for records, volume, statistics and progression."""
    return (getattr(s, "set_type", "") or "") != WARMUP


def kg(s: Any) -> float | None:
    """The weight of a set in kg, or None when it is given in plates or as a speed."""
    return None if (getattr(s, "weight_unit", "") or "") else s.weight


def volume(s: Any) -> float:
    """Weight × reps of one set, 0 for a warm-up and for a weight that is no mass."""
    if not counts(s):
        return 0.0
    return (kg(s) or 0) * (s.reps or 0)
