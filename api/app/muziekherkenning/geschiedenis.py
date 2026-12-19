"""Wat je herkende: per gebruiker een JSON-bestand in de map van de plugin, nieuwste eerst,
hooguit KEEP. Geen tabel en dus geen migratie; weg met Wissen (DELETE /geschiedenis)."""

from __future__ import annotations

import datetime as dt
import json
import os
import tempfile
import uuid
from pathlib import Path
from typing import Any

import anyio

from app import plugins
from app.config import Settings

DIR = "muziekherkenning"
KEEP = 100
_FIELDS = (
    "title",
    "artist",
    "album",
    "year",
    "bron",
    "recording_mbid",
    "artist_mbid",
    "release_mbid",
    "release_group_mbid",
    "link",
)


def _path(settings: Settings, user_id: uuid.UUID) -> Path:
    return plugins.state_dir(settings, DIR) / "geschiedenis" / f"{user_id}.json"


def _read(path: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return []
    return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []


def _write(path: Path, items: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        _unlink(tmp)
        raise


def _unlink(tmp: str) -> None:
    try:
        os.unlink(tmp)
    except OSError:
        pass


async def items(settings: Settings, user_id: uuid.UUID) -> list[dict[str, Any]]:
    return await anyio.to_thread.run_sync(_read, _path(settings, user_id))


async def add(
    settings: Settings, user_id: uuid.UUID, match: dict[str, Any], now: dt.datetime | None = None
) -> dict[str, Any]:
    """Zet een herkend nummer bovenaan (hetzelfde nummer schuift naar boven)."""
    entry = {k: match.get(k) for k in _FIELDS}
    entry["id"] = uuid.uuid4().hex
    entry["at"] = (now or dt.datetime.now(dt.UTC)).isoformat(timespec="seconds")
    path = _path(settings, user_id)

    def change() -> None:
        old = _read(path)
        same = (str(entry["title"]).casefold(), str(entry["artist"]).casefold())
        rest = [
            o
            for o in old
            if (str(o.get("title")).casefold(), str(o.get("artist")).casefold()) != same
        ]
        _write(path, [entry, *rest][:KEEP])

    await anyio.to_thread.run_sync(change)
    return entry


async def remove(settings: Settings, user_id: uuid.UUID, entry_id: str | None = None) -> None:
    """Eén regel weg (entry_id), of alles."""
    path = _path(settings, user_id)

    def change() -> None:
        if entry_id is None:
            _unlink(str(path))
            return
        old = _read(path)
        _write(path, [o for o in old if o.get("id") != entry_id])

    await anyio.to_thread.run_sync(change)
