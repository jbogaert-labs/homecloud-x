"""Achtergrondwerk op één node (BACKLOG punt 45): een ronde die maar op één plek tegelijk mag
lopen, zoals het verversen van agenda-abonnementen of de herinneringen.

In het cluster draait de app op elke node en heeft elke node dezelfde lussen. Voor werk met een
job-rij regelt de rij dat (één node neemt de rij). Voor lussen zonder rij doet `once` het: op
PostgreSQL een advisory lock (pg_try_advisory_lock) op een eigen verbinding, zolang de ronde
duurt. Wie hem niet krijgt, slaat de ronde over; de volgende ronde probeert hij opnieuw. Valt de
node met het slot weg, dan sluit PostgreSQL de verbinding en is het slot vrij. Valt alleen de
verbinding weg, dan stopt de ronde met LockLost: een andere node kan hem dan al hebben. Op
SQLite (één node, één proces) is elke ronde van jezelf.

    async with singleton.once(settings, "agenda-abonnementen") as mine:
        if not mine:
            return 0
        ...

Wie het laatst draaide (BACKLOG punt 55): na elke ronde die van jou was, schrijft `once` in de
tabel setting (sleutel `achtergrond:<naam>`) welke node, wanneer, hoe lang en of het lukte.
A round that was cancelled (the app stopping for an update or restart, or its plugin turned off)
is recorded as stopped, not as failed: a long-running loop such as the downloader queue only ever
ends that way (webcheck 20/12: "failed: CancelledError").
A round that ends the same way as last time (same node, no new error) is written at most every
RECORD_EVERY_S: most rounds run every few seconds and find nothing to do, and a write after each
of them kept the disk busy on an idle server (about 24 syncs a minute). The latest round of this
process stays in memory (`latest`), so /beheer still shows it right away.
GET /api/v1/admin/background toont dat op /beheer, zodat je ziet dat het slot werkt: één
node per ronde, en na een uitval neemt een andere het over.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.config import Settings
from app.db import get_engine
from app.models import Setting

PREFIX = "achtergrond:"
# An unchanged outcome is written at most this often (see the module docstring)
RECORD_EVERY_S = 600.0
# While a round runs, the connection that holds its lock is checked this often, and an answer
# may take this long. When it is gone, another node can take the lock: the round stops
WATCH_EVERY_S = 15.0
WATCH_ANSWER_S = 10.0

# Per (database, round): the latest outcome of this process, and when and what was last written
_latest: dict[tuple[str, str], dict] = {}
_written: dict[tuple[str, str], tuple[tuple, float]] = {}

log = logging.getLogger("platform.singleton")


class LockLost(RuntimeError):
    """The database connection with the lock of this round dropped (a restart or failover of
    PostgreSQL), so the round was stopped: another node may be running it now."""


def key_of(name: str) -> int:
    """Een vaste 64-bits sleutel voor de naam (bigint van PostgreSQL)."""
    return int.from_bytes(
        hashlib.sha256(f"platform:{name}".encode()).digest()[:8], "big", signed=True
    )


@asynccontextmanager
async def once(settings: Settings, name: str) -> AsyncIterator[bool]:
    """True: deze ronde is van jou (houd hem binnen het blok); False: een andere node is bezig."""
    async with _lock(settings, name) as mine:
        if not mine:
            yield False
            return
        started, t0 = datetime.now(UTC), time.monotonic()
        error: str | None = None
        stopped = False
        try:
            yield True
        except asyncio.CancelledError:
            stopped = True
            raise
        except BaseException as exc:
            error = f"{type(exc).__name__}: {exc}"[:300]
            raise
        finally:
            await _record(settings, name, started, time.monotonic() - t0, error, stopped)


async def _record(
    settings: Settings,
    name: str,
    started: datetime,
    seconds: float,
    error: str | None,
    stopped: bool = False,
) -> None:
    """Wie de ronde draaide; een fout hier breekt de ronde nooit."""
    value = {
        "node": settings.node_name,
        "started_at": started.isoformat(),
        "seconds": round(seconds, 3),
        "error": error,
        "stopped": stopped,
    }
    key = (settings.db_url, name)
    _latest[key] = value
    outcome = (settings.node_name, error, stopped)
    now = time.monotonic()
    last = _written.get(key)
    if last is not None and last[0] == outcome and now - last[1] < RECORD_EVERY_S:
        return
    try:
        async with AsyncSession(get_engine(settings)) as session:
            row = await session.get(Setting, (PREFIX + name)[:64])
            if row is None:
                session.add(Setting(key=(PREFIX + name)[:64], value=value))
            else:
                row.value = value
            await session.commit()
        _written[key] = (outcome, now)
    except Exception:  # noqa: BLE001
        log.warning("%s: niet bijgehouden wie de ronde draaide", name, exc_info=True)


def latest(settings: Settings, name: str) -> dict | None:
    """The latest outcome of this round in this process (maybe newer than what is written)."""
    return _latest.get((settings.db_url, name))


@asynccontextmanager
async def _watched(conn: AsyncConnection, name: str) -> AsyncIterator[None]:
    """Stops the block (LockLost) once the connection that holds the lock is gone. A long round,
    such as the downloader queue, otherwise kept running next to the node that took over."""
    lost = False
    limit = asyncio.timeout(None)

    async def watch() -> None:
        nonlocal lost
        while True:
            await asyncio.sleep(WATCH_EVERY_S)
            try:
                async with asyncio.timeout(WATCH_ANSWER_S):
                    await conn.execute(text("SELECT 1"))
                    await conn.commit()
            except Exception:  # noqa: BLE001 - whatever went wrong, the lock is no longer sure
                lost = True
                limit.reschedule(asyncio.get_running_loop().time())
                return

    watcher: asyncio.Task | None = None
    try:
        async with limit:
            watcher = asyncio.create_task(watch(), name=f"singleton {name}")
            yield
    except TimeoutError:
        if not lost:
            raise
        log.warning("%s: slot kwijt (de databaseverbinding viel weg); de ronde stopt", name)
        raise LockLost(name) from None
    finally:
        if watcher is not None:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)


@asynccontextmanager
async def _lock(settings: Settings, name: str) -> AsyncIterator[bool]:
    engine = get_engine(settings)
    if engine.dialect.name != "postgresql":
        yield True
        return
    key = key_of(name)
    async with engine.connect() as conn:
        got = bool(await conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": key}))
        await conn.commit()
        if not got:
            log.debug("%s: een andere node is bezig", name)
        try:
            if got:
                async with _watched(conn, name):
                    yield True
            else:
                yield False
        finally:
            if got and not conn.invalidated:
                try:
                    await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})
                    await conn.commit()
                except Exception:  # noqa: BLE001 - de verbinding sluit, en dan is het slot ook vrij
                    log.warning("%s: slot niet netjes vrijgegeven", name)
