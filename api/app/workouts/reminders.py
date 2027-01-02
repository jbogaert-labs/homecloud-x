"""Reminders of Workouts (plugin workouts, docs/workouts.md), as wger sends them by e-mail.

Two reminders, both off until a user turns them on in Workouts → Settings. They go through the
notification centre: the bell, and with the plugins ntfy and mail also a push notification and
an e-mail.

- weigh: you did not weigh yourself for `remind_weigh_days` days, counted from the last
  weigh-in (someone who never weighed gets no reminder);
- routine: a routine with an end date ends within `remind_routine_days` days.

Once: the setting "workouts-reminded:<user>" remembers what went, {"weigh": "<day of the last
weigh-in>", "routine": {"<routine>": "<end date>"}}. It is saved before the notification goes,
so a crash in between costs one reminder and never sends one twice. `singleton.once` makes sure
that only one node of a cluster runs a round. A round only sends during the day (HOURS), in the
time zone of the platform.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import notify
from app.config import Settings
from app.db import get_engine
from app.models import BodyWeight, Setting, User, WorkoutRoutine

log = logging.getLogger("platform.workouts")

ROUND_S = 1800.0
# A reminder is no reason to wake someone: only between 8 and 21 o'clock
HOURS = range(8, 21)
PROFILE = "workouts:"
STATE = "workouts-reminded:"


def _zone(settings: Settings) -> ZoneInfo:
    try:
        return ZoneInfo(settings.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


async def run_once(settings: Settings, now: datetime | None = None) -> int:
    """One round: sends the reminders that are due. Returns how many."""
    from app import singleton

    local = (now or datetime.now(UTC)).astimezone(_zone(settings))
    if local.hour not in HOURS:
        return 0
    async with singleton.once(settings, "workouts-reminders") as mine:
        if not mine:
            return 0
        return await _run(settings, local.date())


def _days(value: Any, key: str) -> int:
    v = value.get(key) if isinstance(value, dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


async def _run(settings: Settings, today: date) -> int:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    sent = 0
    async with maker() as session:
        rows = (await session.scalars(select(Setting).where(Setting.key.like(f"{PROFILE}%")))).all()
        for row in rows:
            weigh = _days(row.value, "remind_weigh_days")
            routine = _days(row.value, "remind_routine_days")
            if not weigh and not routine:
                continue
            try:
                uid = uuid.UUID(row.key[len(PROFILE) :])
            except ValueError:
                continue
            user = await session.get(User, uid)
            if user is None or user.disabled_at is not None or user.role == "guest":
                continue
            sent += await _for_user(session, uid, weigh, routine, today)
    return sent


async def _for_user(
    session: AsyncSession, uid: uuid.UUID, weigh: int, routine: int, today: date
) -> int:
    row = await session.get(Setting, f"{STATE}{uid}")
    state: dict[str, Any] = (
        dict(row.value) if row is not None and isinstance(row.value, dict) else {}
    )
    todo: list[tuple[dict[str, Any], str]] = []
    if weigh:
        last = await session.scalar(
            select(func.max(BodyWeight.day)).where(BodyWeight.owner_id == uid)
        )
        if (
            last is not None
            and (today - last).days >= weigh
            and state.get("weigh") != last.isoformat()
        ):
            todo.append(({"what": "weigh", "days": (today - last).days}, "/sport/workouts/gewicht"))
            state["weigh"] = last.isoformat()
    if routine:
        went = state.get("routine")
        went = dict(went) if isinstance(went, dict) else {}
        rows = (
            await session.scalars(
                select(WorkoutRoutine)
                .where(
                    WorkoutRoutine.owner_id == uid,
                    WorkoutRoutine.archived.is_(False),
                    WorkoutRoutine.is_template.is_(False),
                    WorkoutRoutine.end.is_not(None),
                    WorkoutRoutine.end >= today,
                    WorkoutRoutine.end <= today + timedelta(days=routine),
                )
                .order_by(WorkoutRoutine.end)
            )
        ).all()
        for r in rows:
            end = r.end.isoformat()
            if went.get(str(r.id)) == end:
                continue
            todo.append(
                (
                    {"what": "routine", "name": r.name, "days": (r.end - today).days, "end": end},
                    f"/sport/workouts/schema/{r.id}",
                )
            )
            went[str(r.id)] = end
        # What ended is forgotten, so the setting stays small
        state["routine"] = {k: v for k, v in went.items() if str(v) >= today.isoformat()}
    if not todo:
        return 0
    if row is None:
        session.add(Setting(key=f"{STATE}{uid}", value=state))
    else:
        row.value = state
    await session.commit()
    for params, link in todo:
        await notify.add(session, [uid], "workouts", params, link)
    return len(todo)


async def loop(settings: Settings) -> None:
    await asyncio.sleep(45)
    while True:
        try:
            await run_once(settings)
        except Exception:  # noqa: BLE001
            log.exception("Sending workout reminders failed")
        await asyncio.sleep(ROUND_S)
