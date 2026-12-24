"""Watch statistics (plugin `kijkstatistieken`, app/kijkstatistieken.py,
docs/kijkstatistieken.md). Not for guests. An administrator sees everyone, others only
themselves (without IP addresses).

    GET    /api/v1/kijkstatistieken?days=&user=    → the charts and top lists
    GET    /api/v1/kijkstatistieken/geschiedenis?days=&user=&mode=&q=&offset=
                                                   → {items, total, more}
    GET    /api/v1/kijkstatistieken/kijkers          → who is in it (admin)
    GET    /api/v1/kijkstatistieken/csv?days=&user=  → the same history as a CSV file
    DELETE /api/v1/kijkstatistieken/{id}           → 204 (admin)"""

from __future__ import annotations

import csv
import io
import uuid
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import kijkstatistieken as K
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import PlayLog, User, now
from app.security import AdminUser, CurrentUser

router = APIRouter(prefix="/api/v1/kijkstatistieken", tags=["kijkstatistieken"])
PAGE = 50
TOP = 10
MAX_ROWS = 100_000
Days = Annotated[int, Query(ge=0, le=36_500)]  # 0: everything


async def _user(user: CurrentUser) -> User:
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")
    return user


Me = Annotated[User, Depends(_user)]


def _where(user: User, days: int, who: uuid.UUID | None) -> list[Any]:
    where: list[Any] = []
    if user.role != "admin":
        # What was watched through your public link is not yours
        where += [PlayLog.user_id == user.id, PlayLog.public.is_(False)]
    elif who is not None:
        where.append(PlayLog.user_id == who)
    if days:
        where.append(PlayLog.started_at >= now() - timedelta(days=days))
    return where


def _zone(settings: Settings) -> tzinfo:
    try:
        return ZoneInfo(settings.timezone)
    except Exception:  # noqa: BLE001 - a wrong setting does not break the page
        return UTC


def _local(at: datetime, zone: tzinfo) -> datetime:
    return K.aware(at).astimezone(zone)


def _hours(ms: int) -> float:
    return round(ms / 3_600_000, 2)


async def _names(session: AsyncSession) -> dict[uuid.UUID, str]:
    return dict((await session.execute(select(User.id, User.display_name))).all())


@router.get("/kijkers")
async def viewers(_: AdminUser, session: Session) -> list[dict[str, str]]:
    seen = (await session.scalars(select(PlayLog.user_id).distinct())).all()
    names = await _names(session)
    found = ({"id": str(i), "name": names.get(i, "?")} for i in seen)
    return sorted(found, key=lambda u: u["name"].casefold())


@router.get("")
async def charts(
    user: Me,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
    days: Days = 30,
    who: Annotated[uuid.UUID | None, Query(alias="user")] = None,
) -> dict[str, Any]:
    rows = (
        await session.execute(
            select(
                PlayLog.user_id,
                PlayLog.profile,
                PlayLog.node_id,
                PlayLog.kind,
                PlayLog.title,
                PlayLog.show,
                PlayLog.started_at,
                PlayLog.played_ms,
                PlayLog.mode,
                PlayLog.reasons,
                PlayLog.client,
                PlayLog.public,
            )
            .where(*_where(user, days, who))
            .order_by(PlayLog.started_at.desc())
            .limit(MAX_ROWS)
        )
    ).all()
    zone = _zone(settings)
    names = await _names(session)
    profiles = await K.profile_names(session)
    per_day: dict[tuple[date, str], int] = defaultdict(int)
    per_hour, per_weekday = [0] * 24, [0] * 7
    modes: Counter[str] = Counter()
    clients: Counter[str] = Counter()
    viewers: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    reasons: Counter[str] = Counter()
    titles: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        at = _local(r.started_at, zone)
        per_day[(at.date(), r.mode)] += r.played_ms
        per_hour[at.hour] += r.played_ms
        per_weekday[at.weekday()] += r.played_ms
        modes[r.mode] += 1
        clients[r.client or "?"] += r.played_ms
        name = names.get(r.user_id, "?")
        if profile := profiles.get((r.user_id, r.profile)):
            name = f"{name} ({profile})"
        viewer = viewers["*" if r.public else name]
        viewer[0] += r.played_ms
        viewer[1] += 1
        if r.mode == "transcode":
            reasons.update(x for x in r.reasons.split(", ") if x)
        # An episode counts for its show
        kind = "show" if r.show else r.kind
        t = titles.setdefault(
            (kind, r.show or r.title),
            {"title": r.show or r.title, "kind": kind, "plays": 0, "ms": 0, "who": set()},
        )
        t["plays"] += 1
        t["ms"] += r.played_ms
        t["who"].add((r.user_id, r.profile))
    first = min((day for day, _ in per_day), default=None)
    today = _local(now(), zone).date()
    start = today - timedelta(days=days - 1) if days else (first or today)
    span = (today - start).days + 1
    unit = "day" if span <= 92 else "week" if span <= 730 else "month"
    bars: dict[tuple[date, str], int] = defaultdict(int)
    for (day, mode), ms in per_day.items():
        bars[(_bucket(max(day, start), unit), mode)] += ms
    keys, day = [], start
    while day <= today:
        if (k := _bucket(day, unit)) not in keys[-1:]:
            keys.append(k)
        day += timedelta(days=1)
    top = sorted(titles.values(), key=lambda t: (-t["ms"], t["title"]))

    def listed(kinds: set[str]) -> list[dict[str, Any]]:
        return [
            {**t, "who": len(t["who"]), "hours": _hours(t["ms"])} for t in top if t["kind"] in kinds
        ][:TOP]

    others = {t["kind"] for t in top} - {"show", "movie"}
    return {
        "plays": len(rows),
        "hours": _hours(sum(r.played_ms for r in rows)),
        "viewers_count": len({(r.user_id, r.profile) for r in rows if not r.public}),
        "unit": unit,
        "days": [
            {
                "day": k.isoformat(),
                **{m: _hours(bars.get((k, m), 0)) for m in ("direct", "remux", "transcode")},
            }
            for k in keys
        ],
        "hours_of_day": [_hours(ms) for ms in per_hour],
        "weekdays": [_hours(ms) for ms in per_weekday],
        "modes": dict(modes),
        "clients": [{"name": n, "hours": _hours(ms)} for n, ms in clients.most_common(TOP)],
        "viewers": [
            {"name": n, "public": n == "*", "hours": _hours(ms), "plays": plays}
            for n, (ms, plays) in sorted(viewers.items(), key=lambda v: -v[1][0])[:TOP]
        ],
        "reasons": [{"name": n, "plays": c} for n, c in reasons.most_common(TOP)],
        "movies": listed({"movie"}),
        "shows": listed({"show"}),
        "videos": listed(others),
    }


def _bucket(day: date, unit: str) -> date:
    if unit == "week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1) if unit == "month" else day


def _out(r: PlayLog, admin: bool, names: Any, profiles: Any) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "user": names.get(r.user_id, "?"),
        "profile": profiles.get((r.user_id, r.profile)),
        "public": r.public,
        "node_id": str(r.node_id) if r.node_id else None,
        "kind": r.kind,
        "title": r.title,
        "show": r.show,
        "started_at": K.aware(r.started_at).isoformat(),
        "ended_at": K.aware(r.ended_at).isoformat(),
        "played_ms": r.played_ms,
        "position_ms": r.position_ms,
        "duration_ms": r.duration_ms,
        "watched": r.watched,
        "mode": r.mode,
        "reasons": [x for x in r.reasons.split(", ") if x],
        "source": r.source,
        "client": r.client,
        "ip": r.ip if admin else "",
    }


@router.get("/geschiedenis")
async def history(
    user: Me,
    session: Session,
    days: Days = 30,
    who: Annotated[uuid.UUID | None, Query(alias="user")] = None,
    mode: Literal["", "direct", "remux", "transcode"] = "",
    q: Annotated[str, Query(max_length=100)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    where = _where(user, days, who)
    if mode:
        where.append(PlayLog.mode == mode)
    for word in q.split()[:5]:
        safe = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        columns = [PlayLog.title, PlayLog.show, PlayLog.client]
        if user.role == "admin":
            columns.append(PlayLog.ip)
        where.append(or_(*(c.ilike(f"%{safe}%", escape="\\") for c in columns)))
    total = int(await session.scalar(select(func.count()).select_from(PlayLog).where(*where)) or 0)
    rows = (
        await session.scalars(
            select(PlayLog)
            .where(*where)
            .order_by(PlayLog.started_at.desc(), PlayLog.id)
            .offset(offset)
            .limit(PAGE)
        )
    ).all()
    names, profiles = await _names(session), await K.profile_names(session)
    admin = user.role == "admin"
    return {
        "items": [_out(r, admin, names, profiles) for r in rows],
        "total": total,
        "more": offset + len(rows) < total,
    }


def _cell(value: Any) -> str:
    """No formulas from a file name in a spreadsheet."""
    text = str(value)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@router.get("/csv")
async def export(
    user: Me,
    session: Session,
    days: Days = 0,
    who: Annotated[uuid.UUID | None, Query(alias="user")] = None,
) -> Response:
    rows = await session.scalars(
        select(PlayLog)
        .where(*_where(user, days, who))
        .order_by(PlayLog.started_at.desc())
        .limit(MAX_ROWS)
    )
    names, profiles = await _names(session), await K.profile_names(session)
    out = io.StringIO()
    writer = csv.writer(out)
    columns = (
        "started_at", "ended_at", "user", "profile", "kind", "show", "title", "played_ms",
        "duration_ms", "watched", "mode", "reasons", "source", "client", "ip",
    )  # fmt: skip
    writer.writerow(columns)
    for r in rows:
        item = _out(r, user.role == "admin", names, profiles)
        item["reasons"] = " ".join(item["reasons"])
        item["profile"] = item["profile"] or ""
        writer.writerow([_cell(item[c]) for c in columns])
    return Response(
        "\ufeff" + out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="plays.csv"'},
    )


@router.delete("/{play_id}", status_code=204)
async def remove(play_id: uuid.UUID, admin: AdminUser, session: Session) -> Response:
    row = await session.get(PlayLog, play_id)
    if row is None:
        raise fail(404, "not_found", "Niet gevonden")
    await session.delete(row)
    await session.commit()
    return Response(status_code=204)
