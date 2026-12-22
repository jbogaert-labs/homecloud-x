"""Write one row of `setting` without a race (bug audit L3).

Reading a key first and then adding a `Setting` when it is missing breaks when two writers create
the same new key at once: the second one fails on the primary key (an IntegrityError, a 500 for
a request or a failed background round). `put` is a single INSERT ... ON CONFLICT (key) DO UPDATE
on SQLite and PostgreSQL, so the last writer wins and nobody fails.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app import dbdialect
from app.models import Setting, now


async def put(session: AsyncSession, key: str, value: Any) -> None:
    """Set `key` to `value` in the caller's transaction (the caller commits)."""
    insert = dbdialect.of(session).insert(Setting.__table__)
    stmt = insert.values(key=key, value=value, updated_at=now()).on_conflict_do_update(
        index_elements=["key"],
        set_={"value": insert.excluded.value, "updated_at": insert.excluded.updated_at},
    )
    await session.execute(stmt)
    # An ORM copy of this row in the session would still show the old value
    for loaded in list(session.identity_map.values()):
        if isinstance(loaded, Setting) and loaded.key == key:
            session.expire(loaded)
