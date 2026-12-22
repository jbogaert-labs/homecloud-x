"""Bookmarks (plugin `bladwijzers`, app/bladwijzers.py, docs/bladwijzers.md). Not for guests.

    GET    /api/v1/bladwijzers?q=&folder=&tag=&show=&sort=&offset=   → {items, total, more}
           folder: an id (with the folders below it) or "none"; show: all | pinned | broken
    POST   /api/v1/bladwijzers                  {url, title?, note?, tags?, folder_id?, pinned?}
                                                → bookmark (the server fetches the page itself)
    GET    /api/v1/bladwijzers/mappen           → {folders, tags, total, unsorted, pinned, broken}
    POST   /api/v1/bladwijzers/mappen           {name, color?, parent_id?} → folder
    PATCH  /api/v1/bladwijzers/mappen/{id}      {name?, color?, parent_id?} (owner)
    DELETE /api/v1/bladwijzers/mappen/{id}?met_inhoud=  → 204 (owner; without: the links stay)
    GET    /api/v1/bladwijzers/mappen/{id}/delen        → {members, public_url} (owner)
    PUT    /api/v1/bladwijzers/mappen/{id}/leden/{user} {can_edit} → 204 (owner)
    DELETE /api/v1/bladwijzers/mappen/{id}/leden/{user} → 204 (owner, or yourself: leave)
    POST   /api/v1/bladwijzers/mappen/{id}/link → {public_url}; DELETE → 204 (owner)
    POST   /api/v1/bladwijzers/bulk             {ids, action, folder_id?, tags?} → {done}
    POST   /api/v1/bladwijzers/import           {text, folder_id?} → {added, skipped, invalid}
    GET    /api/v1/bladwijzers/export           → the bookmarks file (HTML)
    GET    /api/v1/bladwijzers/{id}             → bookmark with blocks (the saved copy)
    PATCH  /api/v1/bladwijzers/{id}             {url?, title?, note?, tags?, folder_id?, pinned?}
    DELETE /api/v1/bladwijzers/{id}             → 204
    POST   /api/v1/bladwijzers/{id}/opnieuw     → 204: fetch the page again (a new copy)

Without an account, with the token of a public link (in the body, so not in the access log):

    POST   /api/v1/bladwijzers/publiek          {token, offset?} → {name, items, total, more}

A change goes to the owner and to everyone a folder is shared with, as event "bladwijzers".
"""

from __future__ import annotations

import re
import secrets
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import bladwijzers as B
from app import websites as ws
from app.db import Session
from app.errors import fail
from app.models import Bookmark, BookmarkFolder, BookmarkMember, User
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/bladwijzers", tags=["bladwijzers"])
PAGE = 60
MAX_IMPORT = 30_000_000
COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


async def _user(user: CurrentUser) -> User:
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")
    return user


Me = Annotated[User, Depends(_user)]


class BookmarkIn(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    title: str = Field("", max_length=300)
    note: str = Field("", max_length=10_000)
    tags: list[str] = Field(default_factory=list, max_length=100)
    folder_id: uuid.UUID | None = None
    pinned: bool = False


class BookmarkPatch(BaseModel):
    url: str | None = Field(None, min_length=1, max_length=2000)
    title: str | None = Field(None, max_length=300)
    note: str | None = Field(None, max_length=10_000)
    tags: list[str] | None = Field(None, max_length=100)
    folder_id: uuid.UUID | None = None
    pinned: bool | None = None


class FolderIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    color: str = Field("", max_length=7)
    parent_id: uuid.UUID | None = None


class FolderPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    color: str | None = Field(None, max_length=7)
    parent_id: uuid.UUID | None = None


class MemberIn(BaseModel):
    can_edit: bool = False


class BulkIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    action: Literal["delete", "move", "tag", "untag", "pin", "unpin", "refresh"]
    folder_id: uuid.UUID | None = None
    tags: list[str] = Field(default_factory=list, max_length=100)


class ImportIn(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_IMPORT)
    folder_id: uuid.UUID | None = None


class PublicIn(BaseModel):
    token: str = Field(min_length=10, max_length=64)
    offset: int = Field(0, ge=0)


def _iso(at: Any) -> str | None:
    at = ws.aware(at)
    return at.isoformat() if at else None


def out(b: Bookmark, access: B.Access) -> dict[str, Any]:
    return {
        "id": str(b.id),
        "url": b.url,
        "title": b.title,
        "note": b.note,
        "tags": B.unpack_tags(b.tags),
        "folder_id": str(b.folder_id) if b.folder_id else None,
        "pinned": b.pinned,
        "saved_at": _iso(b.saved_at),
        "checked_at": _iso(b.checked_at),
        "error": b.error,
        "created_at": _iso(b.created_at),
        "can_edit": _may_edit(b, access),
    }


def _may_see(b: Bookmark, access: B.Access) -> bool:
    return b.owner_id == access.user_id or b.folder_id in access.folders


def _may_edit(b: Bookmark, access: B.Access) -> bool:
    return b.owner_id == access.user_id or b.folder_id in access.edit


def _not_found():
    return fail(404, "not_found", "Niet gevonden")


def _read_only():
    return fail(403, "bookmark_read_only", "Je kan deze map alleen bekijken")


async def _bookmark(
    session: AsyncSession, access: B.Access, bookmark_id: uuid.UUID, *, edit: bool = False
) -> Bookmark:
    b = await session.get(Bookmark, bookmark_id)
    if b is None or not _may_see(b, access):
        raise _not_found()
    if edit and not _may_edit(b, access):
        raise _read_only()
    return b


def _folder(access: B.Access, folder_id: uuid.UUID, *, own: bool = False) -> BookmarkFolder:
    """A folder to put something in; own: to change the folder itself (the owner only)."""
    f = access.folders.get(folder_id)
    if f is None:
        raise _not_found()
    if (own and not access.owns(folder_id)) or folder_id not in access.edit:
        raise _read_only()
    return f


def _url(text: str) -> str:
    try:
        return B.clean_url(text)
    except B.BookmarkError:
        raise fail(422, "bookmark_url", "Geef een adres dat met http of https begint") from None


def _color(text: str) -> str:
    if text and not COLOR.match(text):
        raise fail(422, "bookmark_color", "Kleur moet leeg zijn of zoals #1d5fd1")
    return text


async def _room(session: AsyncSession, owner_id: uuid.UUID) -> int:
    count = await session.scalar(
        select(func.count()).select_from(Bookmark).where(Bookmark.owner_id == owner_id)
    )
    return B.MAX_BOOKMARKS - int(count or 0)


async def _duplicate(
    session: AsyncSession, owner_id: uuid.UUID, key: str, but: uuid.UUID | None = None
) -> None:
    query = select(Bookmark).where(Bookmark.owner_id == owner_id, Bookmark.url_key == key).limit(1)
    if but is not None:
        query = query.where(Bookmark.id != but)
    have = await session.scalar(query)
    if have is not None:
        raise fail(
            409,
            "bookmark_exists",
            f"Deze link staat er al: {have.title or have.url}",
            title=have.title or have.url,
        )


def _visible(access: B.Access):
    shared = access.shared
    mine = Bookmark.owner_id == access.user_id
    return or_(mine, Bookmark.folder_id.in_(shared)) if shared else mine


# --- the list -----------------------------------------------------------------------------------


@router.get("")
async def list_bookmarks(
    user: Me,
    session: Session,
    q: Annotated[str, Query(max_length=200)] = "",
    folder: Annotated[str, Query(max_length=40)] = "",
    tag: Annotated[str, Query(max_length=50)] = "",
    show: Literal["all", "pinned", "broken"] = "all",
    sort: Literal["new", "old", "title"] = "new",
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    access = await B.access(session, user.id)
    where = [_visible(access)]
    if folder == "none":
        where += [Bookmark.folder_id.is_(None), Bookmark.owner_id == user.id]
    elif folder:
        try:
            folder_id = uuid.UUID(folder)
        except ValueError:
            raise _not_found() from None
        if folder_id not in access.folders:
            raise _not_found()
        where.append(Bookmark.folder_id.in_(B.below(access.folders.values(), folder_id)))
    if tag:
        where.append(Bookmark.tags.ilike(f"%\n{B.like(tag)}\n%", escape="\\"))
    if show == "pinned":
        where.append(Bookmark.pinned.is_(True))
    elif show == "broken":
        where += [Bookmark.error.is_not(None), Bookmark.error.not_in(B.NO_COPY)]
    # Every word must be somewhere: the title, address, note, tags or the saved copy
    for word in q.split()[:8]:
        pattern = f"%{B.like(word)}%"
        where.append(
            or_(
                *(
                    column.ilike(pattern, escape="\\")
                    for column in (
                        Bookmark.title,
                        Bookmark.url,
                        Bookmark.note,
                        Bookmark.tags,
                        Bookmark.text,
                    )
                )
            )
        )
    order = {
        "new": (Bookmark.created_at.desc(), Bookmark.id),
        "old": (Bookmark.created_at, Bookmark.id),
        "title": (func.lower(Bookmark.title), Bookmark.id),
    }[sort]
    total = await session.scalar(select(func.count()).select_from(Bookmark).where(*where))
    rows = await session.scalars(
        select(Bookmark).where(*where).order_by(*order).offset(offset).limit(PAGE)
    )
    items = [out(b, access) for b in rows.all()]
    return {"items": items, "total": total, "more": offset + len(items) < int(total or 0)}


@router.post("", status_code=201)
async def add(body: BookmarkIn, user: Me, session: Session) -> dict[str, Any]:
    access = await B.access(session, user.id)
    url = _url(body.url)
    owner = _folder(access, body.folder_id).owner_id if body.folder_id else user.id
    await _duplicate(session, owner, B.url_key(url))
    if await _room(session, owner) < 1:
        raise fail(409, "bookmark_too_many", "Het maximum aantal bladwijzers is bereikt")
    b = Bookmark(
        owner_id=owner,
        added_by=user.id,
        folder_id=body.folder_id,
        url=url,
        url_key=B.url_key(url),
        title=body.title.strip(),
        note=body.note.strip(),
        tags=B.pack_tags(body.tags),
        pinned=body.pinned,
        next_check_at=B.now(),
    )
    session.add(b)
    await session.commit()
    await B.changed(session, owner)
    return out(b, access)


# --- folders ------------------------------------------------------------------------------------


@router.get("/mappen")
async def folders(user: Me, session: Session) -> dict[str, Any]:
    access = await B.access(session, user.id)
    visible = _visible(access)
    counts = dict(
        (
            await session.execute(
                select(Bookmark.folder_id, func.count()).where(visible).group_by(Bookmark.folder_id)
            )
        ).all()
    )
    tags: dict[str, list[Any]] = {}
    for packed, n in (
        await session.execute(
            select(Bookmark.tags, func.count())
            .where(visible, Bookmark.tags != "")
            .group_by(Bookmark.tags)
        )
    ).all():
        for t in B.unpack_tags(packed):
            tags.setdefault(t.casefold(), [t, 0])[1] += n

    async def count(*where: Any) -> int:
        query = select(func.count()).select_from(Bookmark).where(visible, *where)
        return int(await session.scalar(query) or 0)

    names = {}
    if owners := {access.folders[i].owner_id for i in access.shared}:
        names = dict(
            (
                await session.execute(select(User.id, User.display_name).where(User.id.in_(owners)))
            ).all()
        )
    with_members = set(
        (
            await session.scalars(
                select(BookmarkMember.folder_id)
                .join(BookmarkFolder, BookmarkFolder.id == BookmarkMember.folder_id)
                .where(BookmarkFolder.owner_id == user.id)
            )
        ).all()
    )
    return {
        "folders": [
            {
                "id": str(f.id),
                # A shared folder whose parent is not shared is at the top
                "parent_id": str(f.parent_id) if f.parent_id in access.folders else None,
                "name": f.name,
                "color": f.color,
                "count": counts.get(f.id, 0),
                "own": f.owner_id == user.id,
                "owner": names.get(f.owner_id),
                "can_edit": f.id in access.edit,
                "shared": f.id in with_members,
                "public": f.owner_id == user.id and f.public_token is not None,
            }
            for f in sorted(access.folders.values(), key=lambda f: f.name.casefold())
        ],
        "tags": [
            {"name": name, "count": n}
            for name, n in sorted(tags.values(), key=lambda t: t[0].casefold())
        ],
        "total": sum(counts.values()),
        "unsorted": counts.get(None, 0),
        "pinned": await count(Bookmark.pinned.is_(True)),
        "broken": await count(Bookmark.error.is_not(None), Bookmark.error.not_in(B.NO_COPY)),
    }


@router.post("/mappen", status_code=201)
async def add_folder(body: FolderIn, user: Me, session: Session) -> dict[str, str]:
    access = await B.access(session, user.id)
    name = body.name.strip()
    if not name:
        raise fail(422, "bookmark_name", "Geef de map een naam")
    owner = _folder(access, body.parent_id).owner_id if body.parent_id else user.id
    if len(access.folders) >= B.MAX_FOLDERS:
        raise fail(409, "bookmark_too_many", "Het maximum aantal bladwijzers is bereikt")
    f = BookmarkFolder(
        owner_id=owner, parent_id=body.parent_id, name=name, color=_color(body.color)
    )
    session.add(f)
    await session.commit()
    await B.changed(session, owner)
    return {"id": str(f.id)}


@router.patch("/mappen/{folder_id}", status_code=204)
async def edit_folder(
    folder_id: uuid.UUID, body: FolderPatch, user: Me, session: Session
) -> Response:
    access = await B.access(session, user.id)
    f = _folder(access, folder_id, own=True)
    if body.name is not None:
        if not body.name.strip():
            raise fail(422, "bookmark_name", "Geef de map een naam")
        f.name = body.name.strip()
    if body.color is not None:
        f.color = _color(body.color)
    if "parent_id" in body.model_fields_set:
        if body.parent_id is not None:
            _folder(access, body.parent_id, own=True)
            if body.parent_id in B.below(access.folders.values(), folder_id):
                raise fail(422, "bookmark_loop", "Een map kan niet in zichzelf staan")
        f.parent_id = body.parent_id
    await session.commit()
    await B.changed(session, user.id)
    return Response(status_code=204)


@router.delete("/mappen/{folder_id}", status_code=204)
async def remove_folder(
    folder_id: uuid.UUID, user: Me, session: Session, met_inhoud: bool = False
) -> Response:
    """Also the folders below it. The bookmarks in them stay, without a folder, unless
    met_inhoud."""
    access = await B.access(session, user.id)
    _folder(access, folder_id, own=True)
    tell = await B.watchers(session, user.id)
    own = [f for f in access.folders.values() if f.owner_id == user.id]
    ids = B.below(own, folder_id)
    inside = Bookmark.folder_id.in_(ids)
    # Not through the foreign keys: SQLite may have them off for a moment, and the order counts
    if met_inhoud:
        await session.execute(delete(Bookmark).where(inside))
    else:
        await session.execute(update(Bookmark).where(inside).values(folder_id=None))
    await session.execute(delete(BookmarkMember).where(BookmarkMember.folder_id.in_(ids)))
    await session.execute(delete(BookmarkFolder).where(BookmarkFolder.id.in_(ids)))
    await session.commit()
    B.events.publish(tell, B.EVENT, {})
    return Response(status_code=204)


def _public_url(f: BookmarkFolder) -> str | None:
    return f"/b/{f.public_token}" if f.public_token else None


@router.get("/mappen/{folder_id}/delen")
async def sharing(folder_id: uuid.UUID, user: Me, session: Session) -> dict[str, Any]:
    f = _folder(await B.access(session, user.id), folder_id, own=True)
    rows = (
        await session.execute(
            select(User.id, User.display_name, BookmarkMember.can_edit)
            .join(BookmarkMember, BookmarkMember.user_id == User.id)
            .where(BookmarkMember.folder_id == folder_id)
            .order_by(User.display_name)
        )
    ).all()
    return {
        "members": [{"id": str(i), "name": name, "can_edit": edit} for i, name, edit in rows],
        "public_url": _public_url(f),
    }


@router.put("/mappen/{folder_id}/leden/{user_id}", status_code=204)
async def set_member(
    folder_id: uuid.UUID, user_id: uuid.UUID, body: MemberIn, user: Me, session: Session
) -> Response:
    _folder(await B.access(session, user.id), folder_id, own=True)
    other = await session.get(User, user_id)
    if other is None or other.disabled_at or other.role == "guest" or other.id == user.id:
        raise fail(404, "user_not_found", "Gebruiker niet gevonden")
    member = await session.get(BookmarkMember, (folder_id, user_id))
    if member is None:
        session.add(BookmarkMember(folder_id=folder_id, user_id=user_id, can_edit=body.can_edit))
    else:
        member.can_edit = body.can_edit
    await session.commit()
    await B.changed(session, user.id)
    return Response(status_code=204)


@router.delete("/mappen/{folder_id}/leden/{user_id}", status_code=204)
async def remove_member(
    folder_id: uuid.UUID, user_id: uuid.UUID, user: Me, session: Session
) -> Response:
    f = await session.get(BookmarkFolder, folder_id)
    member = await session.get(BookmarkMember, (folder_id, user_id))
    if f is None or member is None or user.id not in (f.owner_id, user_id):
        raise _not_found()
    tell = await B.watchers(session, f.owner_id)
    await session.delete(member)
    await session.commit()
    B.events.publish(tell, B.EVENT, {})
    return Response(status_code=204)


@router.post("/mappen/{folder_id}/link")
async def make_link(folder_id: uuid.UUID, user: Me, session: Session) -> dict[str, str | None]:
    f = _folder(await B.access(session, user.id), folder_id, own=True)
    if f.public_token is None:
        f.public_token = secrets.token_urlsafe(24)
        await session.commit()
        await B.changed(session, user.id)
    return {"public_url": _public_url(f)}


@router.delete("/mappen/{folder_id}/link", status_code=204)
async def remove_link(folder_id: uuid.UUID, user: Me, session: Session) -> Response:
    f = _folder(await B.access(session, user.id), folder_id, own=True)
    f.public_token = None
    await session.commit()
    await B.changed(session, user.id)
    return Response(status_code=204)


# --- several at once, import and export ---------------------------------------------------------


@router.post("/bulk")
async def bulk(body: BulkIn, user: Me, session: Session) -> dict[str, int]:
    """What you may not change is skipped (and not counted)."""
    access = await B.access(session, user.id)
    target = None
    if body.action == "move" and body.folder_id is not None:
        target = _folder(access, body.folder_id)
    rows = (await session.scalars(select(Bookmark).where(Bookmark.id.in_(body.ids)))).all()
    owners, done = set(), 0
    for b in rows:
        if not _may_edit(b, access):
            continue
        if body.action == "move" and target is None and b.owner_id != user.id:
            continue
        owners.add(b.owner_id)
        done += 1
        have = B.unpack_tags(b.tags)
        match body.action:
            case "delete":
                await session.delete(b)
            case "move":
                b.folder_id = body.folder_id
                if target is not None:
                    b.owner_id = target.owner_id
                    owners.add(b.owner_id)
            case "tag":
                b.tags = B.pack_tags([*have, *body.tags])
            case "untag":
                gone = {t.casefold() for t in B.clean_tags(body.tags)}
                b.tags = B.pack_tags(t for t in have if t.casefold() not in gone)
            case "pin" | "unpin":
                b.pinned = body.action == "pin"
            case "refresh":
                b.saved_at, b.next_check_at = None, B.now()
        if body.action != "delete":
            b.updated_at = B.now()
    await session.commit()
    for owner in owners:
        await B.changed(session, owner)
    return {"done": done}


@router.post("/import")
async def import_(body: ImportIn, user: Me, session: Session) -> dict[str, int]:
    """Always into your own bookmarks. The folders of the file are made (or reused by name) under
    folder_id; a link you already have is skipped."""
    access = await B.access(session, user.id)
    if body.folder_id is not None:
        _folder(access, body.folder_id, own=True)
    try:
        items = await B.asyncio.to_thread(B.parse_import, body.text)
    except B.BookmarkError:
        raise fail(
            422,
            "bookmark_import",
            "Dit is geen bladwijzerbestand van een browser en geen export van Linkwarden",
        ) from None
    known = set(
        (await session.scalars(select(Bookmark.url_key).where(Bookmark.owner_id == user.id))).all()
    )
    room = B.MAX_BOOKMARKS - len(known)
    paths = {
        (f.parent_id, f.name.casefold()): f.id
        for f in access.folders.values()
        if f.owner_id == user.id
    }
    at = B.now()
    added = skipped = invalid = 0
    for item in items:
        try:
            url = B.clean_url(item.url)
        except B.BookmarkError:
            invalid += 1
            continue
        key = B.url_key(url)
        if key in known or added >= room:
            skipped += 1
            continue
        known.add(key)
        parent = body.folder_id
        for name in (p.strip()[:100] for p in item.path[:10]):
            if not name:
                continue
            step = (parent, name.casefold())
            if step not in paths:
                if len(paths) >= B.MAX_FOLDERS:
                    break
                f = BookmarkFolder(id=uuid.uuid4(), owner_id=user.id, parent_id=parent, name=name)
                session.add(f)
                await session.flush()  # the parent before the child
                paths[step] = f.id
            parent = paths[step]
        session.add(
            Bookmark(
                owner_id=user.id,
                added_by=user.id,
                folder_id=parent,
                url=url,
                url_key=key,
                title=item.title.strip()[:300],
                note=item.note.strip()[:10_000],
                tags=B.pack_tags(item.tags),
                pinned=item.pinned,
                created_at=min(item.at, at) if item.at else at,
                next_check_at=at,
            )
        )
        added += 1
    await session.commit()
    if added:
        await B.changed(session, user.id)
    return {"added": added, "skipped": skipped, "invalid": invalid}


@router.get("/export")
async def export(user: Me, session: Session) -> Response:
    """Your own bookmarks and folders (not what others share with you)."""
    mine = (
        await session.scalars(select(BookmarkFolder).where(BookmarkFolder.owner_id == user.id))
    ).all()
    rows = (
        await session.scalars(
            select(Bookmark).where(Bookmark.owner_id == user.id).order_by(Bookmark.created_at)
        )
    ).all()
    return Response(
        B.export_html(list(mine), list(rows)),
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="bookmarks.html"',
            "Content-Security-Policy": "sandbox",
        },
    )


# --- public link --------------------------------------------------------------------------------


@router.post("/publiek")
async def public(body: PublicIn, session: Session) -> dict[str, Any]:
    """The links in one folder, for anyone with the link: no saved copies, nothing about who."""
    f = await session.scalar(
        select(BookmarkFolder).where(BookmarkFolder.public_token == body.token)
    )
    if f is None:
        raise _not_found()
    inside = Bookmark.folder_id == f.id
    total = int(await session.scalar(select(func.count()).select_from(Bookmark).where(inside)) or 0)
    rows = (
        await session.scalars(
            select(Bookmark)
            .where(inside)
            .order_by(Bookmark.created_at.desc(), Bookmark.id)
            .offset(body.offset)
            .limit(PAGE)
        )
    ).all()
    return {
        "name": f.name,
        "items": [
            {"url": b.url, "title": b.title, "note": b.note, "tags": B.unpack_tags(b.tags)}
            for b in rows
        ],
        "total": total,
        "more": body.offset + len(rows) < total,
    }


# --- one bookmark (after the fixed paths) -------------------------------------------------------


@router.get("/{bookmark_id}")
async def one(bookmark_id: uuid.UUID, user: Me, session: Session) -> dict[str, Any]:
    access = await B.access(session, user.id)
    b = await _bookmark(session, access, bookmark_id)
    blocks = await session.scalar(select(Bookmark.blocks).where(Bookmark.id == b.id))
    return {**out(b, access), "blocks": blocks or []}


@router.patch("/{bookmark_id}")
async def edit(
    bookmark_id: uuid.UUID, body: BookmarkPatch, user: Me, session: Session
) -> dict[str, Any]:
    access = await B.access(session, user.id)
    b = await _bookmark(session, access, bookmark_id, edit=True)
    before = b.owner_id
    if "folder_id" in body.model_fields_set and body.folder_id != b.folder_id:
        if body.folder_id is not None:
            b.owner_id = _folder(access, body.folder_id).owner_id
        elif b.owner_id != user.id:
            # Out of someone else's folder means: gone for them. Only the owner may do that
            raise _read_only()
        b.folder_id = body.folder_id
    if body.url is not None and (url := _url(body.url)) != b.url:
        with session.no_autoflush:
            await _duplicate(session, b.owner_id, B.url_key(url), but=b.id)
        b.url, b.url_key, b.added_by = url, B.url_key(url), user.id
        b.text, b.blocks, b.saved_at, b.checked_at, b.error = "", None, None, None, None
        b.next_check_at = B.now()
    if body.title is not None:
        b.title = body.title.strip()
    if body.note is not None:
        b.note = body.note.strip()
    if body.tags is not None:
        b.tags = B.pack_tags(body.tags)
    if body.pinned is not None:
        b.pinned = body.pinned
    b.updated_at = B.now()
    await session.commit()
    for owner in {before, b.owner_id}:
        await B.changed(session, owner)
    return out(b, access)


@router.delete("/{bookmark_id}", status_code=204)
async def remove(bookmark_id: uuid.UUID, user: Me, session: Session) -> Response:
    b = await _bookmark(session, await B.access(session, user.id), bookmark_id, edit=True)
    owner = b.owner_id
    await session.delete(b)
    await session.commit()
    await B.changed(session, owner)
    return Response(status_code=204)


@router.post("/{bookmark_id}/opnieuw", status_code=204)
async def refresh(bookmark_id: uuid.UUID, user: Me, session: Session) -> Response:
    """The old copy stays until the new one is there."""
    b = await _bookmark(session, await B.access(session, user.id), bookmark_id, edit=True)
    b.saved_at, b.next_check_at = None, B.now()
    await session.commit()
    await B.changed(session, b.owner_id)
    return Response(status_code=204)
