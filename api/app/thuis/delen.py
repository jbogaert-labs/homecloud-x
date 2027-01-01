"""Een voertuig, plant of winkelkaart delen met huisgenoten (migratie 0077, docs/thuis.md).

Delen gaat met een gebruiker of een groep, om te bekijken (read) of om samen bij te houden (write:
velden, log, planning, bestanden). Verwijderen, archiveren en delen blijft van de eigenaar. De
map van het ding in Bestanden gaat mee: die krijgt een gewone deling, die weer weggaat als het
delen stopt. Bestond die deling al, dan blijft ze van de gebruiker zelf.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Group, GroupMember, HomeItem, HomeShare, Share, User
from app.thuis import kinds as K

# Wat je kunt delen; de planning en de onderdelen volgen hun voertuig
SHARED_KINDS = ("vehicle", "plant", "card")


def for_user(user_id: uuid.UUID) -> ColumnElement[bool]:
    groups = select(GroupMember.group_id).where(GroupMember.user_id == user_id)
    return or_(HomeShare.grantee_id == user_id, HomeShare.group_id.in_(groups))


def visible(user_id: uuid.UUID) -> ColumnElement[bool]:
    """HomeItem's van deze gebruiker en wat met hem gedeeld is."""
    shared = select(HomeShare.item_id).where(for_user(user_id))
    return or_(HomeItem.user_id == user_id, HomeItem.id.in_(shared))


async def level(session: AsyncSession, user_id: uuid.UUID, i: HomeItem) -> str | None:
    """ "own", "write", "read" of None (niet gedeeld)."""
    if i.user_id == user_id:
        return "own"
    rows = await session.scalars(
        select(HomeShare.permission).where(HomeShare.item_id == i.id, for_user(user_id))
    )
    found = set(rows.all())
    return "write" if "write" in found else "read" if found else None


async def members(session: AsyncSession, share: HomeShare) -> set[uuid.UUID]:
    if share.grantee_id is not None:
        return {share.grantee_id}
    rows = await session.scalars(
        select(GroupMember.user_id).where(GroupMember.group_id == share.group_id)
    )
    return set(rows.all())


async def receivers(session: AsyncSession, item_id: uuid.UUID | None) -> set[uuid.UUID]:
    """Wie naast de eigenaar de herinneringen van dit ding krijgt."""
    if item_id is None:
        return set()
    i = await session.get(HomeItem, item_id)
    if i is None:
        return set()
    if i.kind == "vehicle_task":
        try:
            item_id = uuid.UUID(str((i.data or {}).get("voertuig")))
        except ValueError:
            return set()
    out: set[uuid.UUID] = set()
    for s in await session.scalars(
        select(HomeShare).where(HomeShare.item_id == item_id, HomeShare.notify.is_(True))
    ):
        out |= await members(session, s)
    return out - {i.user_id}


async def of_item(session: AsyncSession, i: HomeItem) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(HomeShare, User.display_name, Group.name)
            .outerjoin(User, User.id == HomeShare.grantee_id)
            .outerjoin(Group, Group.id == HomeShare.group_id)
            .where(HomeShare.item_id == i.id)
            .order_by(HomeShare.created_at)
        )
    ).all()
    return [
        {
            "id": str(s.id),
            "name": person or group or "",
            "group": s.group_id is not None,
            "user_id": str(s.grantee_id) if s.grantee_id else None,
            "group_id": str(s.group_id) if s.group_id else None,
            "permission": s.permission,
            "notify": s.notify,
        }
        for s, person, group in rows
    ]


async def sync_folder(session: AsyncSession, i: HomeItem) -> None:
    """De map van het ding gedeeld met wie het ding ziet, met hetzelfde recht. Committet niet."""
    from app.routers import shares as files_shares

    if i.folder_id is None:
        return
    for s in (await session.scalars(select(HomeShare).where(HomeShare.item_id == i.id))).all():
        ours = await session.get(Share, s.file_share_id) if s.file_share_id else None
        if ours is not None and ours.node_id == i.folder_id:
            ours.permission = s.permission
            continue
        if ours is not None:
            await session.delete(ours)
        s.file_share_id = None
        there = await session.scalar(
            select(Share.id).where(
                Share.node_id == i.folder_id,
                Share.grantee_id == s.grantee_id
                if s.grantee_id is not None
                else Share.group_id == s.group_id,
            )
        )
        if there is not None:
            continue
        new = Share(
            node_id=i.folder_id,
            owner_id=i.user_id,
            grantee_id=s.grantee_id,
            group_id=s.group_id,
            permission=s.permission,
        )
        session.add(new)
        await session.flush()
        s.file_share_id = new.id
        files_shares.announce(
            await files_shares.grantees(session, new), "share.created", new.id, new.node_id
        )


async def put(
    session: AsyncSession,
    user: User,
    i: HomeItem,
    *,
    user_id: uuid.UUID | None,
    group_id: uuid.UUID | None,
    permission: str,
    notify: bool,
) -> tuple[HomeShare, bool]:
    """Delen, of het recht van een bestaande deling wijzigen → (deling, nieuw?)."""
    from app.thuis import store

    if (user_id is None) == (group_id is None):
        raise K.Invalid("Kies een persoon of een groep")
    if user_id is not None:
        person = await session.get(User, user_id)
        if person is None or person.role == "guest" or user_id == i.user_id:
            raise K.Invalid("Met deze persoon kun je niet delen", "thuis_share_person")
    elif await session.get(Group, group_id) is None:
        raise K.Invalid("Groep niet gevonden")
    target = HomeShare.grantee_id == user_id if user_id else HomeShare.group_id == group_id
    s = await session.scalar(select(HomeShare).where(HomeShare.item_id == i.id, target))
    new = s is None
    if s is None:
        s = HomeShare(item_id=i.id, grantee_id=user_id, group_id=group_id, created_at=store.now())
        session.add(s)
    s.permission, s.notify = permission, notify
    await session.flush()
    # Een winkelkaart krijgt pas een map met een foto; crud.folder deelt die dan mee
    if i.kind != "card":
        await store.folder_of(session, user, i)  # commit
    await sync_folder(session, i)
    await session.commit()
    return s, new


async def stop(session: AsyncSession, i: HomeItem, share_id: uuid.UUID) -> bool:
    from app.routers import shares as files_shares
    from app.routers import uploads

    s = await session.get(HomeShare, share_id)
    if s is None or s.item_id != i.id:
        return False
    ours = await session.get(Share, s.file_share_id) if s.file_share_id else None
    gone = None
    if ours is not None:
        who = await files_shares.grantees(session, ours)
        gone = (who, ours.id, ours.node_id, ours.owner_id)
        await session.delete(ours)
    await session.delete(s)
    await session.commit()
    if gone is not None:
        files_shares.announce(gone[0], "share.deleted", gone[1], gone[2])
        await uploads.release(session, gone[3], gone[0])
    return True


async def drop_all(session: AsyncSession, i: HomeItem) -> None:
    """Voor het verwijderen van het ding: alle delingen weg, met die van de map."""
    ids = (await session.scalars(select(HomeShare.id).where(HomeShare.item_id == i.id))).all()
    for share_id in ids:
        await stop(session, i, share_id)
