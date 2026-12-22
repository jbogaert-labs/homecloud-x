"""Bookmarks (plugin `bladwijzers`, docs/bladwijzers.md; replaces Linkwarden).

A user saves links in folders, with tags and a note. The server fetches the page once and keeps a
readable copy: `blocks` to read it (headings, paragraphs, lists; never HTML, so nothing from the
page can run in the web app) and `text` to search in. After that it looks every so many days
whether the page still exists; the saved copy then stays as it was.

- The task `loop` (only with the plugin on) takes the bookmarks whose `next_check_at` has passed.
  In the cluster it runs on every node; a bookmark is claimed first (UPDATE with the old value in
  the WHERE), so only one node fetches.
- Fetching goes through app/websites.py (size and time limits) and app/netguard.py: only an admin
  can save pages from the own network, and only with the option `alleen_internet` off.
- Import: the bookmarks file of a browser (Netscape HTML) or the JSON export of Linkwarden.
  Export: the same HTML file, which every browser can read.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import logging
import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import events
from app import websites as ws
from app import websites_text as wt
from app.config import Settings
from app.db import get_engine
from app.models import Bookmark, BookmarkFolder, BookmarkMember

log = logging.getLogger("platform.bladwijzers")
PLUGIN = "bladwijzers"
EVENT = "bladwijzers"
ROUND_S = 10.0
PER_ROUND = 20
PARALLEL = 4
RETRY = timedelta(hours=6)
MAX_BOOKMARKS = 50_000
MAX_FOLDERS = 1_000
MAX_TAGS = 30
MAX_TEXT = 300_000
MAX_BLOCKS = 3_000
MAX_DEPTH = 40


class BookmarkError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def now() -> datetime:
    return datetime.now(UTC)


# --- fields -------------------------------------------------------------------------------------


def clean_url(url: str) -> str:
    url = (url or "").strip()
    if len(url) > 2000 or not ws.URL.match(url):
        raise BookmarkError("url")
    try:
        if not urlsplit(url).hostname:
            raise BookmarkError("url")
    except ValueError as e:
        raise BookmarkError("url") from e
    return url


def url_key(url: str) -> str:
    """The same page, the same key: without the fragment, a trailing slash, www. and http/https."""
    p = urlsplit(url)
    host = (p.hostname or "").removeprefix("www.")
    try:
        port = f":{p.port}" if p.port and p.port not in (80, 443) else ""
    except ValueError:
        port = ""
    plain = urlunsplit(("", host + port, p.path.rstrip("/"), p.query, ""))
    return hashlib.sha256(plain.encode()).hexdigest()


def clean_tags(tags: Iterable[str]) -> list[str]:
    """Without duplicates (upper and lower case are the same tag), in the given order."""
    out: dict[str, str] = {}
    for tag in tags:
        t = re.sub(r"\s+", " ", str(tag)).strip().lstrip("#")[:50]
        if t:
            out.setdefault(t.casefold(), t)
    return list(out.values())[:MAX_TAGS]


def pack_tags(tags: Iterable[str]) -> str:
    cleaned = clean_tags(tags)
    return "\n" + "\n".join(cleaned) + "\n" if cleaned else ""


def unpack_tags(text: str) -> list[str]:
    return [t for t in (text or "").split("\n") if t]


def like(text: str) -> str:
    """For ILIKE ... ESCAPE '\\': the characters % and _ are ordinary text."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# --- folders and access -------------------------------------------------------------------------


@dataclass
class Access:
    """The folders someone sees (own and shared) and what they may do in them."""

    user_id: uuid.UUID
    folders: dict[uuid.UUID, BookmarkFolder] = field(default_factory=dict)
    edit: set[uuid.UUID] = field(default_factory=set)

    def owns(self, folder_id: uuid.UUID) -> bool:
        f = self.folders.get(folder_id)
        return f is not None and f.owner_id == self.user_id

    @property
    def shared(self) -> list[uuid.UUID]:
        return [i for i, f in self.folders.items() if f.owner_id != self.user_id]


def below(folders: Iterable[BookmarkFolder], root: uuid.UUID) -> set[uuid.UUID]:
    """root and every folder under it."""
    children: dict[uuid.UUID | None, list[uuid.UUID]] = {}
    for f in folders:
        children.setdefault(f.parent_id, []).append(f.id)
    found, todo = set(), [root]
    while todo:
        i = todo.pop()
        if i not in found:
            found.add(i)
            todo.extend(children.get(i, ()))
    return found


async def access(session: AsyncSession, user_id: uuid.UUID) -> Access:
    out = Access(user_id)
    own = await session.scalars(select(BookmarkFolder).where(BookmarkFolder.owner_id == user_id))
    for f in own.all():
        out.folders[f.id] = f
        out.edit.add(f.id)
    member = (
        await session.execute(
            select(BookmarkMember.folder_id, BookmarkMember.can_edit, BookmarkFolder.owner_id)
            .join(BookmarkFolder, BookmarkFolder.id == BookmarkMember.folder_id)
            .where(BookmarkMember.user_id == user_id)
        )
    ).all()
    if member:
        owners = {owner for _, _, owner in member}
        theirs = (
            await session.scalars(select(BookmarkFolder).where(BookmarkFolder.owner_id.in_(owners)))
        ).all()
        by_id = {f.id: f for f in theirs}
        for folder_id, can_edit, _ in member:
            for i in below(theirs, folder_id):
                out.folders[i] = by_id[i]
                if can_edit:
                    out.edit.add(i)
    return out


async def watchers(session: AsyncSession, owner_id: uuid.UUID) -> set[uuid.UUID]:
    """The owner and everyone one of their folders is shared with: who hears of a change."""
    rows = await session.scalars(
        select(BookmarkMember.user_id)
        .join(BookmarkFolder, BookmarkFolder.id == BookmarkMember.folder_id)
        .where(BookmarkFolder.owner_id == owner_id)
    )
    return {owner_id, *rows.all()}


async def changed(session: AsyncSession, owner_id: uuid.UUID) -> None:
    events.publish(await watchers(session, owner_id), EVENT, {})


# --- the readable copy --------------------------------------------------------------------------

DROP = wt.SKIP | {
    "nav", "header", "footer", "aside", "form", "button", "select", "input", "textarea", "dialog",
    "menu", "video", "audio", "figure",
}  # fmt: skip
KIND = {
    "h1": "h", "h2": "h", "h3": "h", "h4": "h", "h5": "h", "h6": "h",
    "li": "li", "pre": "pre", "blockquote": "quote",
}  # fmt: skip


def _main(root: wt.El) -> wt.El:
    """The part of the page with the article: the longest <article>, else <main>, else <body>."""
    all_ = wt.descendants(root)
    articles = [e for e in all_ if e.tag == "article"]
    if articles:
        best = max(articles, key=lambda e: len(wt.element_text([e])))
        if len(wt.element_text([best])) > 200:
            return best
    for test in (
        lambda e: e.tag == "main",
        lambda e: e.attrs.get("role") == "main",
        lambda e: e.tag == "body",
    ):
        found = next((e for e in all_ if test(e)), None)
        if found is not None:
            return found
    return root


def blocks_of(root: wt.El) -> list[dict[str, str]]:
    """The article as [{k: h|p|li|quote|pre, t: text}]: text only, never HTML."""
    out: list[dict[str, str]] = []
    buffer: list[str] = []
    size = 0

    def flush(kind: str) -> None:
        nonlocal size
        raw = "".join(buffer)
        buffer.clear()
        text = raw.strip("\n") if kind == "pre" else re.sub(r"\s+", " ", raw).strip()
        if text.strip() and size < MAX_TEXT and len(out) < MAX_BLOCKS:
            text = text[: MAX_TEXT - size]
            size += len(text)
            out.append({"k": kind, "t": text})

    def walk(el: wt.El, kind: str, depth: int) -> None:
        for child in el.children:
            if isinstance(child, str):
                buffer.append(child)
            elif child.tag in DROP:
                continue
            elif child.tag == "br":
                if kind == "pre":
                    buffer.append("\n")
                else:
                    flush(kind)
            elif child.tag in wt.BLOCK and depth < MAX_DEPTH:
                flush(kind)
                inner = KIND.get(child.tag, kind)
                walk(child, inner, depth + 1)
                flush(inner)
            elif depth < MAX_DEPTH:
                walk(child, kind, depth + 1)

    walk(_main(root), "p", 0)
    flush("p")
    return out


@dataclass
class Copy:
    title: str
    blocks: list[dict[str, str]]

    @property
    def text(self) -> str:
        return "\n".join(b["t"] for b in self.blocks)


def _meta_title(root: wt.El) -> str:
    for el in wt.descendants(root):
        if el.tag == "meta" and el.attrs.get("property", "").lower() == "og:title":
            return wt.clean_lines(el.attrs.get("content", ""))
    return ""


def read_copy(body: str, content_type: str) -> Copy:
    ctype = content_type.split(";")[0].strip().lower()
    if "html" in ctype or "xml" in ctype or body.lstrip()[:1] == "<":
        root = wt.parse_html(body)
        title = _meta_title(root) or wt.page_title(root)
        return Copy(title.replace("\n", " ")[:300], blocks_of(root))
    text = body.strip()[:MAX_TEXT]
    return Copy("", [{"k": "pre", "t": text}] if text else [])


# --- fetching -----------------------------------------------------------------------------------


def _options() -> dict[str, Any]:
    from app import plugins

    return plugins.options_of(plugins.current(), PLUGIN)


def recheck_days() -> int:
    try:
        return max(0, min(3650, int(_options().get("controle_dagen", 30))))
    except (TypeError, ValueError):
        return 30


def _internet_only(role: str | None) -> bool:
    return bool(_options().get("alleen_internet", True)) or role != "admin"


# Errors of a page that exists but has no text to keep (a PDF, an image, something very large)
NO_COPY = {"kind", "too_big"}


async def visit(session: AsyncSession, b: Bookmark, role: str | None) -> None:
    """Fetch the page: the first time (or when asked again: saved_at is empty) keep a copy, later
    only look whether it is still there."""
    at, days = now(), recheck_days()
    again = at + timedelta(days=days) if days else None
    copy: Copy | None = None
    error: str | None = None
    first = b.saved_at is None
    try:
        page = await ws.fetch_page(b.url, _internet_only(role))
        if first:
            copy = await asyncio.to_thread(read_copy, page.text, page.ctype)
    except ws.WatchError as e:
        error = e.code
    except Exception:  # noqa: BLE001 - a strange page never stops the round
        log.exception("bladwijzers: a page could not be read")
        error = "parse"
    values: dict[str, Any] = {"checked_at": at, "error": error, "next_check_at": again}
    if copy is not None:
        values |= {"saved_at": at, "text": copy.text, "blocks": copy.blocks}
        if not b.title and copy.title:
            values["title"] = copy.title
    elif error and error not in NO_COPY and first and b.checked_at is None:
        # The first visit failed: one more try soon, afterwards at the normal pace
        values["next_check_at"] = at + RETRY
    await session.execute(
        update(Bookmark)
        # Changed in the meantime (another address)? Then this result is not about it anymore
        .where(Bookmark.id == b.id, Bookmark.url == b.url)
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    await changed(session, b.owner_id)


async def claim(session: AsyncSession, b: Bookmark) -> bool:
    r = await session.execute(
        update(Bookmark)
        .where(Bookmark.id == b.id, Bookmark.next_check_at == b.next_check_at)
        .values(next_check_at=now() + RETRY)
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return r.rowcount == 1


async def run_round(settings: Settings) -> int:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        ids = (
            await session.scalars(
                select(Bookmark.id)
                .where(Bookmark.next_check_at <= now())
                .order_by(Bookmark.next_check_at)
                .limit(PER_ROUND)
            )
        ).all()
    gate = asyncio.Semaphore(PARALLEL)
    done = 0

    async def one(bookmark_id: uuid.UUID) -> None:
        nonlocal done
        async with gate, maker() as session:
            b = await session.get(Bookmark, bookmark_id)
            if b is None or b.next_check_at is None or not await claim(session, b):
                return
            # The role of whoever set the address, not of the owner of the folder: a member of an
            # admin's shared folder must not reach the own network through it
            role = await ws.role_of(session, b.added_by) if b.added_by else None
            await visit(session, b, role)
            done += 1

    if ids:
        await asyncio.gather(*(one(i) for i in ids))
    return done


async def loop(settings: Settings) -> None:
    """The task of the plugin."""
    await asyncio.sleep(5)
    while True:
        n = 0
        try:
            n = await run_round(settings)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - try again next round
            log.exception("bladwijzers: round failed")
        # A full round (after an import): go straight on
        await asyncio.sleep(1 if n >= PER_ROUND else ROUND_S)


# --- import and export --------------------------------------------------------------------------


@dataclass
class Item:
    url: str
    title: str = ""
    note: str = ""
    tags: list[str] = field(default_factory=list)
    path: tuple[str, ...] = ()
    pinned: bool = False
    at: datetime | None = None


def _when(value: Any) -> datetime | None:
    """A unix time (browser) or an ISO time (Linkwarden)."""
    try:
        if isinstance(value, (int, float)) or str(value or "").isdigit():
            seconds = float(value)
            # Firefox and Chrome sometimes write milliseconds or microseconds
            while seconds > 1e11:
                seconds /= 1000
            return datetime.fromtimestamp(seconds, UTC) if seconds > 0 else None
        if value:
            at = datetime.fromisoformat(str(value))
            return at if at.tzinfo else at.replace(tzinfo=UTC)
    except (ValueError, OverflowError, OSError):
        pass
    return None


class _Netscape(wt.HTMLParser):
    """The bookmarks file of a browser: <H3> is a folder, <DL> its content, <A> a link, <DD> the
    description of the link before it."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[Item] = []
        self.path: list[str | None] = []
        self.folder: str | None = None
        self.into: str | None = None
        self.buffer: list[str] = []

    def _end(self) -> None:
        text = re.sub(r"\s+", " ", "".join(self.buffer)).strip()
        self.buffer.clear()
        if self.into == "h3":
            self.folder = text
        elif self.into == "a" and self.items:
            self.items[-1].title = text
        elif self.into == "dd" and self.items:
            self.items[-1].note = text
        self.into = None

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag not in ("h3", "a", "dd", "dl", "dt"):
            return
        self._end()
        a = {k: v or "" for k, v in attrs}
        if tag == "dl":
            self.path.append(self.folder)
            self.folder = None
        elif tag == "a":
            tags = [x for x in a.get("tags", "").split(",") if x.strip()]
            path = tuple(p for p in self.path if p)
            self.items.append(
                Item(a.get("href", ""), tags=tags, path=path, at=_when(a.get("add_date")))
            )
        if tag in ("h3", "a", "dd"):
            self.into = tag

    def handle_endtag(self, tag: str) -> None:
        if tag in ("h3", "a", "dl"):
            self._end()
        if tag == "dl" and self.path:
            self.path.pop()

    def handle_data(self, data: str) -> None:
        if self.into:
            self.buffer.append(data)


def _linkwarden(data: Any) -> list[Item]:
    """Linkwarden, Settings → Data → Export: {collections: [{id, parentId, name, links: [...]}],
    pinnedLinks: [...]}."""
    if not isinstance(data, dict) or not isinstance(data.get("collections"), list):
        raise BookmarkError("import")
    collections = [c for c in data["collections"] if isinstance(c, dict)]
    by_id = {c.get("id"): c for c in collections}
    pinned = {
        x.get("id") if isinstance(x, dict) else x
        for x in (data.get("pinnedLinks") or [])
        if isinstance(x, (dict, int, str))
    }
    out: list[Item] = []
    for c in collections:
        path: list[str] = []
        walk, seen = c, set()
        while isinstance(walk, dict) and walk.get("id") not in seen:
            seen.add(walk.get("id"))
            path.insert(0, str(walk.get("name") or ""))
            parent = walk.get("parentId")
            walk = by_id.get(parent) if parent is not None else None
        for link in c.get("links") or []:
            if not isinstance(link, dict):
                continue
            tags = [
                str(t.get("name") or "") if isinstance(t, dict) else str(t)
                for t in (link.get("tags") or [])
            ]
            out.append(
                Item(
                    str(link.get("url") or ""),
                    title=str(link.get("name") or ""),
                    note=str(link.get("description") or ""),
                    tags=tags,
                    path=tuple(p for p in path if p and p != "Unorganized"),
                    pinned=link.get("id") in pinned and link.get("id") is not None,
                    at=_when(link.get("importDate") or link.get("createdAt")),
                )
            )
    return out


def parse_import(text: str) -> list[Item]:
    head = text.lstrip("\ufeff \t\r\n")
    if head[:1] == "{":
        try:
            return _linkwarden(json.loads(head))
        except (ValueError, RecursionError) as e:
            raise BookmarkError("import") from e
    parser = _Netscape()
    parser.feed(head)
    parser.close()
    parser._end()
    if not parser.items:
        raise BookmarkError("import")
    return parser.items


def export_html(folders: list[BookmarkFolder], items: list[Bookmark]) -> str:
    """The bookmarks file every browser (and Linkwarden) can import."""
    children: dict[uuid.UUID | None, list[BookmarkFolder]] = {}
    for f in sorted(folders, key=lambda f: f.name.casefold()):
        children.setdefault(f.parent_id, []).append(f)
    inside: dict[uuid.UUID | None, list[Bookmark]] = {}
    for b in items:
        inside.setdefault(b.folder_id, []).append(b)
    e = html.escape
    out = [
        "<!DOCTYPE NETSCAPE-Bookmark-file-1>",
        '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">',
        "<TITLE>Bookmarks</TITLE>",
        "<H1>Bookmarks</H1>",
    ]

    def level(folder_id: uuid.UUID | None, depth: int) -> None:
        pad = "    " * depth
        out.append(f"{pad}<DL><p>")
        for f in children.get(folder_id, ()):
            out.append(f"{pad}    <DT><H3>{e(f.name)}</H3>")
            level(f.id, depth + 1)
        for b in inside.get(folder_id, ()):
            at = ws.aware(b.created_at)
            tags = ",".join(t.replace(",", " ") for t in unpack_tags(b.tags))
            attrs = f' ADD_DATE="{int(at.timestamp())}"' + (f' TAGS="{e(tags)}"' if tags else "")
            out.append(f'{pad}    <DT><A HREF="{e(b.url)}"{attrs}>{e(b.title or b.url)}</A>')
            if b.note:
                out.append(f"{pad}    <DD>{e(b.note)}")
        out.append(f"{pad}</DL><p>")

    level(None, 0)
    return "\n".join(out) + "\n"
