"""De songtekst van een nummer (M9, songteksten).

GET /api/v1/media/lyrics/{node_id}   → LyricsOut | 404 (het nummer niet leesbaar) | 503 media_off

Alleen voor een bestand dat de gebruiker nu mag lezen (zoals de kijkvoortgang,
media_progress.readable). Geen songtekst is geen fout: 200 met source None en geen regels, zodat
de speler niets hoeft te onthouden over wat ontbreekt. Waar de tekst vandaan komt en hoe LRC
gelezen wordt: media/lyrics.py.
"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app import access
from app.config import Settings, get_settings
from app.db import Session
from app.media import analysis, lyrics, runtime
from app.models import Node, User
from app.routers import files
from app.routers.media_play import maker
from app.routers.media_progress import readable
from app.security import CurrentUser
from app.storage import BlobStore

router = APIRouter(prefix="/api/v1/media/lyrics", tags=["media"])

CACHE = {"Cache-Control": "private, max-age=300"}


class LyricLine(BaseModel):
    ms: int | None = None
    text: str


class LyricsOut(BaseModel):
    source: Literal["file", "tag"] | None = None
    synced: bool = False
    lines: list[LyricLine] = Field(default_factory=list)


def _read(path: Path) -> bytes | None:
    try:
        with path.open("rb") as f:
            data = f.read(lyrics.MAX_BYTES + 1)
    except OSError:
        return None
    return data if len(data) <= lyrics.MAX_BYTES else None


async def _sidecar(session, user: User, node: Node) -> Node | None:
    """Het .lrc-bestand naast het nummer dat de gebruiker ook mag lezen, of None."""
    if node.parent_id is None:
        return None
    rows = await session.scalars(
        select(Node)
        .where(
            Node.parent_id == node.parent_id,
            Node.kind == "file",
            Node.deleted_at.is_(None),
            Node.blob_id.is_not(None),
            func.lower(Node.name) == lyrics.lrc_name(node.name),
        )
        .order_by(Node.name)
        .limit(4)
    )
    for found in rows:
        if found.size > lyrics.MAX_BYTES:
            continue
        try:
            got = await files.get_tree_access(session, user, found.id, "read")
        except HTTPException:
            continue
        if got.owner and await access.trashed(session, found.id):
            continue
        return found
    return None


def _out(source: Literal["file", "tag"], parsed: lyrics.Parsed) -> LyricsOut:
    return LyricsOut(
        source=source,
        synced=parsed.synced,
        lines=[LyricLine(ms=line.ms, text=line.text) for line in parsed.lines],
    )


@router.get("/{node_id}", response_model=LyricsOut)
async def get_lyrics(
    node_id: uuid.UUID,
    user: CurrentUser,
    request: Request,
    response: Response,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
):
    runtime.require(request)
    node = await readable(session, user, node_id)
    sha = node.blob_id
    side = await _sidecar(session, user, node)
    side_sha = side.blob_id if side is not None else None
    await session.close()  # geen verbinding vast terwijl we lezen (regel 8)
    response.headers.update(CACHE)
    if side_sha:
        path = BlobStore(settings.blob_dir).path(side_sha)
        data = await runtime.until_stopped(request.app, asyncio.to_thread(_read, path))
        if data:
            parsed = lyrics.parse(lyrics.decode(data))
            if parsed.lines:
                return _out("file", parsed)
    probe = await analysis.load(maker(settings), sha) if sha else None
    text = lyrics.tag_text(probe.tags, probe.truncated) if probe is not None else None
    if text:
        parsed = lyrics.parse(text)
        if parsed.lines:
            return _out("tag", parsed)
    return LyricsOut()
