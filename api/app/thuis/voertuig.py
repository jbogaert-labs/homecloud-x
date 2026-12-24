"""Rekenen met de kilometerstand van een voertuig (docs/thuis.md, "Vehicles").

Een herinnering heeft een dag nodig, een onderhoudsbeurt om de 15.000 km niet. Daarom schat
estimate() de dag waarop een kilometerstand gehaald wordt, uit wat er het laatste jaar gereden is.
Elke nieuwe stand (tanken, laden, onderhoud, km) schat opnieuw; is de stand gehaald, dan is het de
dag van de eerste stand die erover ging.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, timedelta
from typing import Any

from app.models import HomeItem, HomeLog
from app.thuis import kinds as K

# Zo ver terug telt voor het gemiddelde, en zoveel dagen zijn er minstens nodig
WINDOW_DAYS = 365
MIN_DAYS = 7
# Verder dan dit vooruit zegt een schatting niets
MAX_AHEAD = 3650
LEAD_SERVICE = 14
LEAD_TASK = 7


def _day(x: HomeLog) -> date:
    at = x.at if x.at.tzinfo is not None else x.at.replace(tzinfo=UTC)
    return at.date()


def km_text(km: float) -> str:
    return f"{round(km):,}".replace(",", ".") + " km"


def readings(i: HomeItem, logs: Iterable[HomeLog]) -> list[tuple[date, float]]:
    """Alle kilometerstanden, oudste eerst; de stand bij aankoop hoort bij de aankoopdatum."""
    out = []
    for x in logs:
        km = K.number((x.data or {}).get("km"))
        if km is not None:
            out.append((_day(x), km))
    data = i.data or {}
    start, bought = K.number(data.get("km_start")), data.get("aankoopdatum")
    if start is not None and bought and (d := K.parse_date(bought)):
        out.append((d, start))
    return sorted(out)


def per_day(points: list[tuple[date, float]]) -> float | None:
    """Kilometers per dag over het laatste jaar met standen."""
    if not points:
        return None
    last_day, _ = points[-1]
    window = [p for p in points if (last_day - p[0]).days <= WINDOW_DAYS]
    if (last_day - window[0][0]).days < MIN_DAYS:
        window = points
    days = (last_day - window[0][0]).days
    distance = max(km for _, km in window) - min(km for _, km in window)
    if days < MIN_DAYS or distance <= 0:
        return None
    return distance / days


def estimate(points: list[tuple[date, float]], goal: float) -> tuple[date | None, bool]:
    """(de dag waarop deze stand gehaald wordt of is, gehaald?)."""
    for day, km in points:
        if km >= goal:
            return day, True
    rate = per_day(points)
    if rate is None:
        return None, False
    ahead = (goal - max(km for _, km in points)) / rate
    if ahead > MAX_AHEAD:
        return None, False
    return points[-1][0] + timedelta(days=round(ahead)), False


def next_service(i: HomeItem, logs: list[HomeLog]) -> float | None:
    """De kilometerstand van het volgende onderhoud: de laatste beurt + onderhoud_elke_km. Een
    beurt zonder stand telt met de laatste stand van toen."""
    every = K.number((i.data or {}).get("onderhoud_elke_km"))
    if not every or every <= 0:
        return None
    points = readings(i, logs)
    done = max((x for x in logs if x.kind == "onderhoud"), key=_day, default=None)
    base = None
    if done is not None:
        base = K.number((done.data or {}).get("km"))
        if base is None:
            base = max((km for d, km in points if d <= _day(done)), default=None)
    if base is None:
        base = K.number((i.data or {}).get("km_start"))
    if base is None:
        base = min((km for _, km in points), default=None)
    return None if base is None else base + every


def _auto(key: str, title: str, goal: float, points: list, lead: int) -> K.Auto | None:
    due, reached = estimate(points, goal)
    if due is None:
        return None
    # Een andere titel zodra de stand gehaald is: dan komt er wél een nieuwe melding
    text = f"{title} ({'' if reached else '± '}{km_text(goal)})"
    return K.Auto(key, text, due, lead=lead, estimate=True)


def service_auto(i: HomeItem, logs: list[HomeLog]) -> K.Auto | None:
    goal = next_service(i, logs)
    if goal is None:
        return None
    return _auto("onderhoud_km", f"Onderhoud {i.title}", goal, readings(i, logs), LEAD_SERVICE)


def task_auto(task: HomeItem, vehicle: HomeItem, logs: list[HomeLog]) -> K.Auto | None:
    """De herinnering van een geplande klus: op zijn datum of op zijn kilometerstand, wat eerst
    komt."""
    data: dict[str, Any] = task.data or {}
    title = f"{task.title}: {vehicle.title}"
    found = []
    if data.get("datum") and (d := K.parse_date(data["datum"])):
        found.append(K.Auto("planning", title, d, lead=LEAD_TASK))
    if goal := K.number(data.get("km")):
        a = _auto("planning", title, goal, readings(vehicle, logs), LEAD_TASK)
        if a is not None:
            found.append(a)
    return min(found, key=lambda a: a.due, default=None)
