"""Goals of a nutrition plan given as a share of the energy or per kg of body weight.

A plan keeps its goals in grams (food_plan.goal_*). Since migration 0086 the goal for protein,
carbohydrates or fat can also be given in another unit (food_plan.goal_units):

- "pct": a share of the energy goal, in percent. 30 % of 2400 kcal as fat is 80 g (protein and
  carbohydrates count 4 kcal per gram, fat 9);
- "gkg": grams per kg of body weight. 2 g/kg at 80 kg is 160 g.

The grams are worked out again every time the plan is read, from the energy goal of the plan
and the latest body weight (Workouts → Body weight), so the goal follows your weight. When that
is not possible (no energy goal, never weighed), the grams saved with the plan are used.
"""

from __future__ import annotations

from typing import Any

UNITS = ("pct", "gkg")
# kcal per gram
ENERGY = {"protein": 4.0, "carbs": 4.0, "fat": 9.0}
KEYS = tuple(ENERGY)
LIMIT = {"pct": 100.0, "gkg": 20.0}


def clean(value: Any) -> dict[str, dict[str, Any]] | None:
    """The valid part of {"protein": {"unit": "gkg", "value": 2}}, or None when nothing is left."""
    if not isinstance(value, dict):
        return None
    out: dict[str, dict[str, Any]] = {}
    for key in KEYS:
        v = value.get(key)
        if not isinstance(v, dict) or v.get("unit") not in UNITS:
            continue
        n = v.get("value")
        if isinstance(n, bool) or not isinstance(n, int | float):
            continue
        if 0 < n <= LIMIT[v["unit"]]:
            out[key] = {"unit": v["unit"], "value": round(float(n), 2)}
    return out or None


def grams(
    key: str, unit: str, value: float, kcal: float | None, weight: float | None
) -> float | None:
    """The goal in grams, or None when what it depends on is not known."""
    if unit == "pct":
        return round(kcal * value / 100 / ENERGY[key], 1) if kcal else None
    if unit == "gkg":
        return round(weight * value, 1) if weight else None
    return None


def resolve(
    saved: dict[str, float | None], units: Any, weight: float | None
) -> dict[str, float | None]:
    """The goals in grams: `saved` (kcal, protein, carbs, fat, fiber as saved with the plan),
    with the goals in another unit worked out again."""
    out = dict(saved)
    for key, u in (clean(units) or {}).items():
        g = grams(key, u["unit"], u["value"], saved.get("kcal"), weight)
        if g is not None:
            out[key] = g
    return out
