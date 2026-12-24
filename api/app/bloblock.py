"""A lock per content (SHA-256) that holds on every node.

BlobStore.lock keeps deduplicating and cleaning up apart within one process. With several active
nodes on one PostgreSQL database that is not enough: node A deletes the row of content nobody uses
any more, node B receives the same content, finds it on disk and throws its own copy away, and then
A deletes the file. B's new file is left without content.

So on PostgreSQL whoever adds a reference to content (files.add_ref), takes back a failed upload
(files.place_file), moves content between the blob folders (blobsplit) or cleans it up
(files.collect_garbage) also holds an advisory lock on that content, until the end of its
transaction. If the node dies, PostgreSQL ends the transaction and the lock is free. On SQLite
there is one process and BlobStore.lock is enough: these functions then do nothing.

Order: BlobStore.lock first, then this lock, then rows. Cleaning up never waits for this lock (see
`try_hold`), so it cannot be part of a deadlock on it.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.singleton import key_of


def _key(sha: str) -> dict[str, int]:
    return {"k": key_of(f"blob:{sha}")}


def shared(session: AsyncSession) -> bool:
    """Can other nodes use this database at the same time?"""
    return session.get_bind().dialect.name == "postgresql"


async def hold(session: AsyncSession, sha: str) -> None:
    """Take the lock on this content until the end of the transaction; waits for another node."""
    if shared(session):
        await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), _key(sha))


async def try_hold(session: AsyncSession, sha: str) -> bool:
    """Like hold, but False right away if another transaction has it."""
    if not shared(session):
        return True
    return bool(await session.scalar(text("SELECT pg_try_advisory_xact_lock(:k)"), _key(sha)))
