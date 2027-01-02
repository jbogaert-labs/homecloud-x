"""Opslag van Thuis: dingen, hun log en herinneringen (migratie 0049, docs/thuis.md).

Alles per gebruiker: een ding, log of herinnering van een ander bestaat voor jou niet (404),
behalve een voertuig of plant die met je gedeeld is (delen.py): die vind je met reach en items(…,
shared=True). Een log of herinnering blijft altijd van de eigenaar van het ding.
Na elke wijziging aan een ding of zijn log berekent sync_auto de vaste herinneringen opnieuw
(kinds.autos)."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import vertaal
from app.models import HomeItem, HomeLog, HomeReminder, Node, User
from app.thuis import delen, voertuig
from app.thuis import kinds as K

MAX_ITEMS = 5000
MAX_LOGS = 20000
# De bijlagen van een log: de id's van bestanden in de map van het ding
FILES = "bestanden"
MAX_FILES = 50
ROOT = "Thuis"
FOLDERS = {
    "vehicle": "Voertuigen",
    "plant": "Planten",
    "thing": "Inventaris",
    "chore": "Huisonderhoud",
    "cost": "Vaste kosten",
    "recipe": "Recepten",
    "document": "Documentenkluis",
    "card": "Winkelkaarten",
}


class NotFound(LookupError):
    pass


def now() -> datetime:
    return datetime.now(UTC)


def today() -> date:
    from app.config import get_settings

    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo(get_settings().timezone)).date()
    except Exception:  # noqa: BLE001
        return datetime.now(UTC).date()


def aware(at: datetime) -> datetime:
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


def at_of(value: Any) -> datetime:
    """Een tijdstip voor een log: een datum wordt 12:00 UTC die dag (geen verschuiving van dag
    door de tijdzone), een volledige tijd blijft."""
    if isinstance(value, datetime):
        return aware(value)
    if isinstance(value, str) and "T" in value:
        try:
            return aware(datetime.fromisoformat(value.replace("Z", "+00:00")))
        except ValueError:
            pass
    d = K.parse_date(value) if value else None
    if d is None:
        return now()
    return datetime.combine(d, time(12), UTC)


# --- dingen ---------------------------------------------------------------------------------


def item_out(i: HomeItem) -> dict[str, Any]:
    return {
        "id": str(i.id),
        "kind": i.kind,
        "title": i.title,
        "data": i.data or {},
        "folder_id": str(i.folder_id) if i.folder_id else None,
        "archived": i.archived,
        "source": i.source,
        "created_at": aware(i.created_at).isoformat(),
        "updated_at": aware(i.updated_at).isoformat(),
    }


def log_out(x: HomeLog) -> dict[str, Any]:
    return {
        "id": str(x.id),
        "item_id": str(x.item_id),
        "kind": x.kind,
        "at": aware(x.at).isoformat(),
        "value": x.value,
        "data": x.data or {},
        "source": x.source,
    }


def reminder_out(r: HomeReminder, day: date | None = None) -> dict[str, Any]:
    day = day or today()
    return {
        "id": str(r.id),
        "item_id": str(r.item_id) if r.item_id else None,
        "plugin": r.plugin,
        "key": r.key,
        "title": r.title,
        "due": r.due.isoformat(),
        "every": r.every,
        "unit": r.unit,
        "lead_days": r.lead_days,
        "notes": r.notes,
        "active": r.active,
        "done_at": aware(r.done_at).isoformat() if r.done_at else None,
        "days_left": (r.due - day).days,
    }


async def items(
    session: AsyncSession,
    user_id: uuid.UUID,
    kinds: tuple[str, ...],
    archived: bool | None = None,
    shared: bool = False,
) -> list[HomeItem]:
    """De dingen van deze gebruiker; shared: ook wat met hem gedeeld is."""
    whose = delen.visible(user_id) if shared else HomeItem.user_id == user_id
    q = select(HomeItem).where(whose, HomeItem.kind.in_(kinds))
    if archived is not None:
        q = q.where(HomeItem.archived.is_(archived))
    return list((await session.scalars(q.order_by(func.lower(HomeItem.title)))).all())


async def own(
    session: AsyncSession, user_id: uuid.UUID, item_id: uuid.UUID, kinds: tuple[str, ...]
) -> HomeItem:
    i = await session.get(HomeItem, item_id)
    if i is None or i.user_id != user_id or i.kind not in kinds:
        raise NotFound
    return i


async def reach(
    session: AsyncSession,
    user_id: uuid.UUID,
    item_id: uuid.UUID,
    kinds: tuple[str, ...],
    need: str = "read",
) -> tuple[HomeItem, str]:
    """Een eigen of met deze gebruiker gedeeld ding → (ding, "own"/"write"/"read"). Te weinig recht
    geeft K.Forbidden, niet gedeeld NotFound."""
    i = await session.get(HomeItem, item_id)
    level = await delen.level(session, user_id, i) if i is not None and i.kind in kinds else None
    if i is None or level is None:
        raise NotFound
    if need != "read" and level != "own" and not (need == "write" and level == "write"):
        raise K.Forbidden
    return i, level


async def create(
    session: AsyncSession,
    user_id: uuid.UUID,
    kind: str,
    title: str,
    data: dict[str, Any],
    *,
    source: str | None = None,
    item_id: uuid.UUID | None = None,
    commit: bool = True,
) -> HomeItem:
    count = await session.scalar(
        select(func.count()).select_from(HomeItem).where(HomeItem.user_id == user_id)
    )
    if (count or 0) >= MAX_ITEMS:
        raise K.Invalid("Te veel dingen in Thuis")
    clean = K.coerce(kind, data)
    if (check := K.KINDS[kind].check) is not None:
        clean = check(clean)
    i = HomeItem(
        id=item_id or uuid.uuid4(),
        user_id=user_id,
        kind=kind,
        title=title.strip()[:300] or vertaal.pick("Zonder naam", "Untitled"),
        data=clean,
        source=source,
        created_at=now(),
        updated_at=now(),
    )
    session.add(i)
    await session.flush()
    await sync_auto(session, i)
    if commit:
        await session.commit()
    return i


async def update(
    session: AsyncSession, i: HomeItem, changes: dict[str, Any], *, commit: bool = True
) -> HomeItem:
    if changes.get("data") is not None:
        merged = {**(i.data or {}), **K.coerce(i.kind, changes["data"], partial=True)}
        merged = {k: v for k, v in merged.items() if v not in (None, "", [])}
        check = K.KINDS[i.kind].check
        i.data = check(merged) if check is not None else merged
    if "title" in changes and changes["title"] is not None:
        i.title = str(changes["title"]).strip()[:300] or i.title
    if changes.get("archived") is not None:
        i.archived = bool(changes["archived"])
    i.updated_at = now()
    await sync_auto(session, i)
    if commit:
        await session.commit()
    return i


async def of_vehicle(session: AsyncSession, i: HomeItem, kind: str) -> list[HomeItem]:
    """De planning (vehicle_task) of de onderdelen (vehicle_part) van een voertuig."""
    rows = await session.scalars(
        select(HomeItem).where(HomeItem.user_id == i.user_id, HomeItem.kind == kind)
    )
    return [x for x in rows.all() if (x.data or {}).get("voertuig") == str(i.id)]


async def remove(session: AsyncSession, i: HomeItem) -> None:
    if i.kind in delen.SHARED_KINDS:
        await delen.drop_all(session, i)
    if i.kind == "vehicle":
        for task in await of_vehicle(session, i, "vehicle_task"):
            await session.execute(delete(HomeReminder).where(HomeReminder.item_id == task.id))
            await session.delete(task)
        for part in await of_vehicle(session, i, "vehicle_part"):
            part.data = {k: v for k, v in part.data.items() if k != "voertuig"}
    await session.execute(delete(HomeLog).where(HomeLog.item_id == i.id))
    await session.execute(delete(HomeReminder).where(HomeReminder.item_id == i.id))
    await session.delete(i)
    await session.commit()


# --- log ------------------------------------------------------------------------------------


async def logs(session: AsyncSession, item_id: uuid.UUID, limit: int = 5000) -> list[HomeLog]:
    rows = await session.scalars(
        select(HomeLog).where(HomeLog.item_id == item_id).order_by(HomeLog.at.desc()).limit(limit)
    )
    return list(rows.all())


def log_data(
    kind: K.Kind, log_kind: str, data: dict[str, Any]
) -> tuple[float | None, dict[str, Any]]:
    """De velden van een log: getallen als getal, de rest als korte tekst; value = het veld dat
    de soort als getal kiest."""
    if log_kind not in kind.logs:
        raise K.Invalid(f"Onbekende soort: {log_kind}")
    out: dict[str, Any] = {}
    for key, value in (data or {}).items():
        if not re.fullmatch(r"[a-z_]{1,30}", str(key)) or value in (None, "", []):
            continue
        if key == FILES:
            # Alleen via set_files, dat nakijkt of de bestanden bij het ding horen
            if isinstance(value, list):
                out[key] = [str(x)[:36] for x in value][:MAX_FILES]
            continue
        if isinstance(value, bool):
            out[key] = value
        elif isinstance(value, (int, float)):
            out[key] = value
        else:
            out[key] = str(value)[: K.MAX_TEXT]
    field = kind.logs[log_kind]
    value = K.number(out.get(field)) if field else None
    if field and value is not None:
        out[field] = value
    return value, out


async def add_log(
    session: AsyncSession,
    i: HomeItem,
    log_kind: str,
    at: Any,
    data: dict[str, Any],
    *,
    source: str | None = None,
    commit: bool = True,
    sync: bool = True,
) -> HomeLog:
    value, clean = log_data(K.KINDS[i.kind], log_kind, data)
    x = HomeLog(
        user_id=i.user_id,
        item_id=i.id,
        kind=log_kind,
        at=at_of(at),
        value=value,
        data=clean,
        source=source,
    )
    session.add(x)
    await session.flush()
    if sync:
        await sync_auto(session, i)
    if commit:
        await session.commit()
    return x


async def set_files(session: AsyncSession, i: HomeItem, x: HomeLog, ids: list[uuid.UUID]) -> None:
    """De bijlagen van een log: alleen bestanden uit de map van dit ding."""
    there = {f["id"] for f in await files_in(session, i.folder_id)}
    wanted = list(dict.fromkeys(str(n) for n in ids))[:MAX_FILES]
    if any(n not in there for n in wanted):
        raise K.Invalid("Dat bestand staat niet in de map van dit ding", "thuis_file")
    data = {k: v for k, v in (x.data or {}).items() if k != FILES}
    x.data = {**data, FILES: wanted} if wanted else data
    await session.commit()


async def last_per_kind(session: AsyncSession, item_id: uuid.UUID) -> dict[str, date]:
    rows = await session.execute(
        select(HomeLog.kind, func.max(HomeLog.at))
        .where(HomeLog.item_id == item_id)
        .group_by(HomeLog.kind)
    )
    return {k: aware(at).date() for k, at in rows.all() if at is not None}


# --- herinneringen --------------------------------------------------------------------------


async def _autos(session: AsyncSession, i: HomeItem) -> list[K.Auto]:
    """Wat kinds.autos uit de velden haalt, en voor voertuigen ook wat van de kilometerstand
    afhangt."""
    if i.archived:
        return []
    out = K.autos(i.kind, i.title, i.data or {}, await last_per_kind(session, i.id), today())
    extra = None
    if i.kind == "vehicle":
        extra = voertuig.service_auto(i, await logs(session, i.id))
    elif i.kind == "vehicle_task":
        v = await vehicle_of(session, i)
        if v is not None and not v.archived:
            extra = voertuig.task_auto(i, v, await logs(session, v.id))
    return [*out, extra] if extra is not None else out


async def vehicle_of(session: AsyncSession, i: HomeItem) -> HomeItem | None:
    """Het voertuig van een geplande klus of een onderdeel."""
    try:
        v = await session.get(HomeItem, uuid.UUID(str((i.data or {}).get("voertuig"))))
    except ValueError:
        return None
    return v if v is not None and v.kind == "vehicle" and v.user_id == i.user_id else None


async def sync_auto(session: AsyncSession, i: HomeItem) -> None:
    """De vaste herinneringen van dit ding gelijk zetten: nieuwe erbij, gewijzigde bijwerken, wat
    niet meer geldt weg. Een gearchiveerd ding heeft er geen. Bij een voertuig ook die van zijn
    planning (een nieuwe kilometerstand verschuift ze)."""
    kind = K.KINDS[i.kind]
    wanted = {a.key: a for a in await _autos(session, i)}
    rows = (
        await session.scalars(
            select(HomeReminder).where(HomeReminder.item_id == i.id, HomeReminder.key.is_not(None))
        )
    ).all()
    have = {r.key: r for r in rows}
    for key, r in have.items():
        if key not in wanted:
            await session.delete(r)
    for key, a in wanted.items():
        r = have.get(key)
        if r is None:
            r = HomeReminder(
                user_id=i.user_id, item_id=i.id, plugin=kind.plugin, key=key, created_at=now()
            )
            session.add(r)
        elif a.estimate and r.title == a.title[:300]:
            # Een schatting die wat schuift, meldt niet opnieuw
            if r.notified_for is not None and r.due != a.due:
                early = r.notified_for < r.due
                r.notified_for = a.due - timedelta(days=a.lead) if early else a.due
        elif r.due != a.due or a.estimate:
            # Een nieuwe vervaldag (bv. een nieuwe keuringsdatum): weer aan, opnieuw melden
            r.active, r.notified_for = True, None
        r.title, r.due, r.every, r.unit, r.lead_days = a.title[:300], a.due, a.every, a.unit, a.lead
    await session.flush()
    if i.kind == "vehicle":
        for task in await of_vehicle(session, i, "vehicle_task"):
            await sync_auto(session, task)


async def _shared(session: AsyncSession, user_id: uuid.UUID) -> list[uuid.UUID]:
    """Wat met deze gebruiker gedeeld is, met de planning van die voertuigen."""
    rows = [i for i in await items(session, user_id, delen.SHARED_KINDS, shared=True)]
    out = [i.id for i in rows if i.user_id != user_id]
    for i in rows:
        if i.user_id != user_id and i.kind == "vehicle":
            out += [t.id for t in await of_vehicle(session, i, "vehicle_task")]
    return out


async def reminders(
    session: AsyncSession,
    user_id: uuid.UUID,
    plugins: list[str] | None = None,
    item_id: uuid.UUID | None = None,
    shared: bool = False,
) -> list[HomeReminder]:
    """De herinneringen van deze gebruiker; shared: ook die van dingen die met hem gedeeld zijn."""
    q = select(HomeReminder).where(
        or_(
            HomeReminder.user_id == user_id,
            HomeReminder.item_id.in_(await _shared(session, user_id)),
        )
        if shared
        else HomeReminder.user_id == user_id
    )
    if plugins is not None:
        q = q.where(HomeReminder.plugin.in_(plugins))
    if item_id is not None:
        q = q.where(HomeReminder.item_id == item_id)
    return list((await session.scalars(q.order_by(HomeReminder.due, HomeReminder.title))).all())


TASK_LOGS = ("onderhoud", "herstelling", "upgrade")


async def finish_task(
    session: AsyncSession,
    task: HomeItem,
    at: Any = None,
    km: float | None = None,
    kost: float | None = None,
) -> HomeLog | None:
    """Een geplande klus is klaar: in de log van het voertuig, en van het bord."""
    v = await vehicle_of(session, task)
    data = task.data or {}
    x = None
    if v is not None:
        soort = data.get("soort") if data.get("soort") in TASK_LOGS else "onderhoud"
        fields = {
            "omschrijving": task.title,
            "km": km,
            "kost": kost if kost is not None else data.get("kost"),
            "notities": data.get("notities"),
        }
        x = await add_log(session, v, soort, at or today(), fields, commit=False)
    task.data = {**data, "status": "klaar"}
    task.archived, task.updated_at = True, now()
    await sync_auto(session, task)
    await session.commit()
    return x


async def done(
    session: AsyncSession, r: HomeReminder, when: date | None = None
) -> HomeReminder | None:
    """Gedaan: een vaste herinnering met een log-soort (bv. water geven) krijgt die log en wordt
    herberekend; een herhalende schuift één periode op (vanaf vandaag of de vervaldag, de
    laatste); een eenmalige gaat uit."""
    when = when or today()
    r.done_at = now()
    r.notified_for = None
    if r.item_id is not None and r.key:
        i = await session.get(HomeItem, r.item_id)
        if i is not None and i.kind == "vehicle_task":
            await finish_task(session, i, when)
            return await session.get(HomeReminder, r.id)
        kind = K.KINDS[i.kind] if i is not None else None
        if i is not None and kind is not None and r.key in kind.done_logs:
            await add_log(session, i, kind.done_logs[r.key], when, {}, commit=False)
            await session.commit()
            return await session.get(HomeReminder, r.id)
    if r.every:
        # Te laat gedaan: vanaf vandaag; op tijd: vanaf de vervaldag
        r.due = K.add_period(max(when, r.due), r.every, r.unit)
    else:
        r.active = False
    await session.commit()
    return r


# --- map in Bestanden -----------------------------------------------------------------------


def safe_name(name: str) -> str:
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", " ", name).strip(" .")
    return name[:120] or vertaal.pick("Zonder naam", "Untitled")


async def folder_of(session: AsyncSession, user: User, i: HomeItem) -> Node:
    """De map van dit ding in Bestanden (Thuis/<soort>/<naam>): de bestaande, of een nieuwe."""
    from app.routers import files as files_router

    if i.folder_id:
        n = await session.get(Node, i.folder_id)
        if n is not None and n.deleted_at is None and n.kind == "dir":
            return n
    root = await session.get(Node, user.root_id) if user.root_id else None
    if root is None:
        raise K.Invalid("Je hebt geen eigen bestanden")
    parent = root
    for part in (ROOT, FOLDERS.get(i.kind, i.kind)):
        found = await files_router.sibling(session, parent.id, part)
        if found is not None and found.kind == "dir" and found.deleted_at is None:
            parent = found
            continue
        name = part if found is None else await files_router.free_name(session, parent.id, part)
        n = Node(parent_id=parent.id, owner_id=user.id, name=name, kind="dir")
        session.add(n)
        await session.flush()
        parent = n
    name = safe_name(i.title)
    if await files_router.sibling(session, parent.id, name):
        name = await files_router.free_name(session, parent.id, name)
    folder = Node(parent_id=parent.id, owner_id=user.id, name=name, kind="dir")
    session.add(folder)
    await session.flush()
    i.folder_id = folder.id
    await session.commit()
    return folder


async def files_in(session: AsyncSession, folder_id: uuid.UUID | None) -> list[dict[str, Any]]:
    if folder_id is None:
        return []
    rows = await session.scalars(
        select(Node)
        .where(Node.parent_id == folder_id, Node.kind == "file", Node.deleted_at.is_(None))
        .order_by(Node.created_at.desc())
        .limit(500)
    )
    return [{"id": str(n.id), "name": n.name, "mime": n.mime, "size": n.size} for n in rows.all()]


async def save_file(
    session: AsyncSession, settings: Any, user: User, folder: Node, name: str, content: bytes
) -> Node:
    """Een bestand (bv. een foto uit een import) in een map van Bestanden van deze gebruiker."""
    import anyio

    from app.routers import files as files_router
    from app.storage import BlobStore

    blobs = BlobStore(settings.blob_dir)

    async def chunks():
        yield content

    tmp, sha, size = await blobs.receive(chunks(), 0)
    try:
        return await files_router.place_file(
            session,
            blobs,
            user,
            folder,
            files_router.clean_name(name),
            "rename",
            sha,
            size,
            tmp,
            actor=user,
        )
    finally:
        await anyio.Path(tmp).unlink(missing_ok=True)
