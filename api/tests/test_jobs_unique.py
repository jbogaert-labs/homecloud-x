"""One waiting job per key, also when requests arrive together (migration 0081)."""

from __future__ import annotations

import asyncio
import importlib

import pytest
import sqlalchemy as sa
from alembic import command
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import jobs
from app.db import get_engine
from app.models import Job
from tests.test_migration_0006 import migrate
from tests.test_migration_0007 import settings_at

pytestmark = pytest.mark.anyio

MIGRATION = importlib.import_module("migrations.versions.0081_db_upkeep")


@pytest.fixture
def kind(monkeypatch):
    async def run(_settings, _payload):
        raise jobs.Defer(0, "later")

    monkeypatch.setitem(jobs._kinds, "t.uniek", jobs.Kind(run=run))


async def _rows(settings):
    async with async_sessionmaker(get_engine(settings))() as s:
        query = select(Job.key, Job.status).where(Job.type == "t.uniek").order_by(Job.key)
        return [tuple(r) for r in await s.execute(query)]


async def test_together_makes_one(client, settings):
    maker = async_sessionmaker(get_engine(settings))

    async def one(n):
        async with maker() as s:
            if n % 2:
                made = await jobs.enqueue_many(s, "t.uniek", [({}, "b"), ({}, "a"), ({}, "a")])
            else:
                made = [await jobs.enqueue(s, "t.uniek", {}, key=k) for k in ("a", "b")]
            await s.commit()
            return made

    for _ in range(5):
        await asyncio.gather(*(one(n) for n in range(8)))
    assert await _rows(settings) == [("a", "queued"), ("b", "queued")]


async def test_back_in_the_queue_next_to_its_successor(client, settings, kind):
    """A running job that goes back while its successor waits: both stay, the work of neither is
    lost, and the unique index does not stop it."""
    maker = async_sessionmaker(get_engine(settings))
    async with maker() as s:
        await jobs.enqueue(s, "t.uniek", {"n": 1}, key="k")
        await s.commit()
    job = await jobs.claim(settings)
    async with maker() as s:
        assert await jobs.chain(s, "t.uniek", {"n": 2}, "k") is not None
        await s.commit()
    await jobs.execute(settings, job)
    assert sorted(await _rows(settings), key=str) == [("k", "queued"), (None, "queued")]


async def test_restart_and_retry_with_twins(client, settings):
    maker = async_sessionmaker(get_engine(settings))
    async with maker() as s:
        s.add_all(Job(type="t.uniek", key="k", status="running") for _ in range(2))
        s.add(Job(type="t.uniek", key="k", status="queued"))
        await s.commit()
    assert await jobs.recover(settings) == 2
    rows = await _rows(settings)
    assert [r[1] for r in rows] == ["queued"] * 3 and [r[0] for r in rows].count("k") == 1
    async with maker() as s:
        await s.execute(sa.update(Job).values(status="failed"))
        await s.execute(sa.update(Job).values(key="k"))
        await s.commit()
        assert await jobs.retry_failed(s) == 3
        await s.commit()
    assert [r[0] for r in await _rows(settings)].count("k") == 1


async def test_migration_keeps_the_work_of_twins(tmp_path):
    settings = settings_at(tmp_path, "db")
    await migrate(settings, command.upgrade, MIGRATION.down_revision)
    async with get_engine(settings).begin() as conn:
        for i in range(3):
            await conn.execute(
                sa.text(
                    "INSERT INTO job (id, type, key, status, payload, attempts, max_attempts, "
                    "run_after, created_at) VALUES (:id, 'x', 'k', 'queued', '{}', 0, 3, :t, :t)"
                ),
                {"id": f"{i:032x}", "t": f"2026-12-2{i} 00:00:00"},
            )
    await migrate(settings, command.upgrade, "head")
    async with get_engine(settings).connect() as conn:
        keys = (await conn.execute(sa.text("SELECT key FROM job ORDER BY created_at"))).scalars()
        assert list(keys) == ["k", None, None]
    await migrate(settings, command.downgrade, MIGRATION.down_revision)
    await migrate(settings, command.upgrade, "head")
