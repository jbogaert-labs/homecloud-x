"""One request at a time per upload, also with several active nodes.

routers/uploads.py keeps a lock per upload in memory: enough for one process. With several active
nodes on one PostgreSQL database, a client that loses its connection can continue on another node
while the first still writes, and two nodes can finish the same upload twice. So on PostgreSQL
whoever has the lock in memory also takes a lease in the row of the upload: a token of its own and
a time until which it is valid (0082).

- The lease is valid for LEASE_S and renewed every RENEW_S, on a short connection of its own: a
  PATCH can take hours and must not keep a database connection all that time.
- A node that dies stops renewing; another node can continue after at most LEASE_S.
- A node that cannot renew (database unreachable) stops writing before its lease ends (MARGIN_S),
  so before another node can get it. `confirm` checks once more in the transaction that turns the
  upload into a file.
- Only the clock of the database counts for who has it, so nodes may differ in time.

On SQLite there is one process: `lease` then does nothing and is always yours.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

import anyio
from sqlalchemy import DateTime, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db import get_engine
from app.models import Upload
from app.singleton import key_of

log = logging.getLogger("platform.uploads")

LEASE_S = 60.0
RENEW_S = 15.0
MARGIN_S = 10.0
POLL_S = 0.25  # while waiting for another node


def shared(settings: Settings) -> bool:
    """Can other nodes use this database at the same time?"""
    return settings.db_url.startswith("postgresql")


def _now():
    # Not now(): that is the start of the transaction, also after waiting for the row
    return func.clock_timestamp(type_=DateTime(timezone=True))


class Lease:
    def __init__(self, upload_id: uuid.UUID, token: uuid.UUID | None, until: float) -> None:
        self.upload_id = upload_id
        self.token = token  # None: SQLite, always ours
        self.until = until  # time.monotonic() until which we may count on it

    @property
    def lost(self) -> bool:
        return self.token is not None and time.monotonic() >= self.until

    async def confirm(self, session: AsyncSession) -> bool:
        """Still ours? Locks the row, so nobody can take it over until this transaction ends."""
        if self.token is None:
            return True
        found = await session.scalar(
            select(Upload.id)
            .where(Upload.id == self.upload_id, Upload.lease == self.token)
            .with_for_update()
        )
        return found is not None


async def _take(settings: Settings, upload_id: uuid.UUID) -> Lease | None:
    token, asked = uuid.uuid4(), time.monotonic()
    async with get_engine(settings).begin() as conn:
        result = await conn.execute(
            update(Upload)
            .where(
                Upload.id == upload_id,
                or_(Upload.lease.is_(None), Upload.lease_until < _now()),
            )
            .values(lease=token, lease_until=_now() + timedelta(seconds=LEASE_S))
        )
    return Lease(upload_id, token, asked + LEASE_S - MARGIN_S) if result.rowcount else None


async def _exists(settings: Settings, upload_id: uuid.UUID) -> bool:
    async with get_engine(settings).connect() as conn:
        return await conn.scalar(select(Upload.id).where(Upload.id == upload_id)) is not None


async def _renew(settings: Settings, lease: Lease) -> None:
    while True:
        await asyncio.sleep(RENEW_S)
        asked = time.monotonic()
        try:
            async with asyncio.timeout(RENEW_S), get_engine(settings).begin() as conn:
                result = await conn.execute(
                    update(Upload)
                    .where(Upload.id == lease.upload_id, Upload.lease == lease.token)
                    .values(lease_until=_now() + timedelta(seconds=LEASE_S))
                )
        except Exception as e:  # noqa: BLE001 - try again; `until` says when it is too late
            log.warning("Upload %s: lease not renewed (%s)", lease.upload_id, type(e).__name__)
            continue
        if not result.rowcount:
            lease.until = 0.0  # the upload is gone, or another node has it
            return
        lease.until = asked + LEASE_S - MARGIN_S


async def _release(settings: Settings, lease: Lease) -> None:
    try:
        async with asyncio.timeout(RENEW_S), get_engine(settings).begin() as conn:
            await conn.execute(
                update(Upload)
                .where(Upload.id == lease.upload_id, Upload.lease == lease.token)
                .values(lease=None, lease_until=None)
            )
    except Exception as e:  # noqa: BLE001 - it ends by itself after LEASE_S
        log.warning("Upload %s: lease not released (%s)", lease.upload_id, type(e).__name__)


@asynccontextmanager
async def lease(
    settings: Settings, upload_id: uuid.UUID, wait: float | None = 0
) -> AsyncIterator[Lease | None]:
    """The lease on this upload within the block. None: another node has it (after waiting `wait`
    seconds; None waits as long as it takes), or the upload no longer exists. Only under the lock
    in memory, and without an open transaction of the caller."""
    if not shared(settings):
        yield Lease(upload_id, None, 0.0)
        return
    deadline = None if wait is None else time.monotonic() + wait
    while (mine := await _take(settings, upload_id)) is None:
        if deadline is not None and time.monotonic() >= deadline:
            break
        if not await _exists(settings, upload_id):
            break
        await asyncio.sleep(POLL_S)
    if mine is None:
        yield None
        return
    renewing = asyncio.create_task(_renew(settings, mine), name="upload lease")
    try:
        yield mine
    finally:
        renewing.cancel()
        with anyio.CancelScope(shield=True):
            with contextlib.suppress(asyncio.CancelledError):
                await renewing
            await _release(settings, mine)


async def hold_owner(session: AsyncSession, owner_id: uuid.UUID) -> None:
    """Reserving room in the quota of this owner: one node at a time, until the end of the
    transaction. On SQLite the lock in memory (files.user_lock) is enough."""
    if session.get_bind().dialect.name == "postgresql":
        await session.execute(
            text("SELECT pg_advisory_xact_lock(:k)"), {"k": key_of(f"uploads:{owner_id}")}
        )
