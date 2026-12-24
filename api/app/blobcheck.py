"""`app.cli blobs-check`: kloppen de database en de bestanden op schijf met elkaar?

- Ontbreekt: de database verwijst naar inhoud die er niet is, of met een andere grootte. Dat hoort
  nooit; na het terugzetten van een back-up zegt het dat de bestanden ouder zijn dan de database.
- Zonder verwijzing: inhoud op schijf zonder rij in de database. Dat blijft over als de app stopt
  tussen het wissen van de rij en het bestand (files.collect_garbage), of als de database ouder is
  dan de bestanden. Het neemt alleen ruimte in. Jonger dan een dag telt niet: een upload zet eerst
  het bestand neer en dan de rij.

Zonder optie wordt er alleen gelezen. Met --opzij gaan bestanden zonder verwijzing naar
<data>/blobs-los/; er wordt niets gewist. Mag terwijl de app draait: na het verplaatsen kijkt hij
nog eens, en wat intussen toch een rij kreeg, gaat terug.
"""

from __future__ import annotations

import os
import re
import shutil
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import anyio.to_thread
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db import get_engine
from app.models import Blob
from app.storage import BlobStore

SHA = re.compile(r"[0-9a-f]{64}")
MIN_AGE = 24 * 3600  # s
BATCH = 500
ASIDE = "blobs-los"


@dataclass
class Report:
    checked: int = 0
    missing: list[str] = field(default_factory=list)
    wrong_size: list[str] = field(default_factory=list)
    loose: list[Path] = field(default_factory=list)
    loose_bytes: int = 0
    moved: int = 0

    @property
    def ok(self) -> bool:
        return not (self.missing or self.wrong_size)


def _batches(store: BlobStore, before: float) -> Iterator[list[tuple[Path, int]]]:
    """Alle inhoud op schijf die ouder is dan before, in stukken: (pad, grootte)."""
    found: list[tuple[Path, int]] = []
    for root in [store.root, *store.others()]:
        for folder, dirs, names in os.walk(root):
            dirs[:] = [d for d in dirs if not d.startswith(".")]  # .tmp en .weg
            for name in filter(SHA.fullmatch, names):
                path = Path(folder, name)
                try:
                    stat = path.stat()
                except OSError:
                    continue  # intussen weg
                if stat.st_mtime < before:
                    found.append((path, stat.st_size))
                if len(found) >= BATCH:
                    yield found
                    found = []
    if found:
        yield found


def _sizes(store: BlobStore, shas: list[str]) -> dict[str, int | None]:
    out: dict[str, int | None] = {}
    for sha in shas:
        try:
            out[sha] = store.path(sha).stat().st_size
        except OSError:
            out[sha] = None
    return out


async def _known(session: AsyncSession, shas: list[str]) -> set[str]:
    rows = await session.scalars(select(Blob.sha256).where(Blob.sha256.in_(shas)))
    known = set(rows)
    await session.commit()
    return known


async def _move(session: AsyncSession, aside: Path, path: Path) -> bool:
    target = aside / path.name

    def rename(a: Path, b: Path) -> None:
        b.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        shutil.move(a, b)  # ook als blobs-media op een andere schijf staat

    try:
        await anyio.to_thread.run_sync(rename, path, target)
    except FileNotFoundError:
        return False
    if await _known(session, [path.name]):
        await anyio.to_thread.run_sync(rename, target, path)
        return False
    return True


async def check(settings: Settings, move: bool = False) -> Report:
    store, report = BlobStore(settings.blob_dir), Report()
    async with async_sessionmaker(get_engine(settings), expire_on_commit=False)() as session:
        last = ""
        while True:
            rows = (
                await session.execute(
                    select(Blob.sha256, Blob.size)
                    .where(Blob.sha256 > last, Blob.ref_count > 0)
                    .order_by(Blob.sha256)
                    .limit(BATCH)
                )
            ).all()
            await session.commit()
            if not rows:
                break
            last = rows[-1].sha256
            sizes = await anyio.to_thread.run_sync(_sizes, store, [r.sha256 for r in rows])
            # Wat er niet is, kan intussen gewoon verwijderd zijn: dan is de rij ook weg
            gone = [sha for sha, size in sizes.items() if size is None]
            still = await _known(session, gone) if gone else set()
            report.checked += len(rows)
            report.missing += sorted(still)
            report.wrong_size += [r.sha256 for r in rows if sizes[r.sha256] not in (None, r.size)]
        batches = _batches(store, time.time() - MIN_AGE)
        while batch := await anyio.to_thread.run_sync(next, batches, None):
            known = await _known(session, [path.name for path, _ in batch])
            for path, size in batch:
                if path.name in known:
                    continue
                if move and await _move(session, settings.data_dir / ASIDE, path):
                    report.moved += 1
                report.loose.append(path)
                report.loose_bytes += size
    return report
