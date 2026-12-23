"""settingstore.put: writers that create the same new key at once all succeed (audit L3)."""

import asyncio

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app import settingstore
from app.db import get_engine
from app.models import Setting
from app.weer import cache

pytestmark = pytest.mark.anyio


async def test_three_writers_one_new_key(client, settings):
    engine = get_engine(settings)

    async def write(i: int) -> None:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            await cache.put(session, "test:race", {"i": i})

    for _ in range(10):
        cache._mem.clear()
        await asyncio.gather(*(write(i) for i in range(3)))
        async with AsyncSession(engine) as session:
            row = await session.get(Setting, "test:race")
            assert row is not None and row.value["i"] in (0, 1, 2)
            await session.delete(row)
            await session.commit()


async def test_put_refreshes_a_loaded_row(client, settings):
    async with AsyncSession(get_engine(settings), expire_on_commit=False) as session:
        await settingstore.put(session, "test:loaded", {"v": 1})
        await session.commit()
        row = await session.get(Setting, "test:loaded")
        assert row.value == {"v": 1}
        await settingstore.put(session, "test:loaded", {"v": 2})
        await session.commit()
        assert (await session.get(Setting, "test:loaded")).value == {"v": 2}
