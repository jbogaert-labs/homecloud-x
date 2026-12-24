"""The database answers slowly, is busy, or only takes reads: a clear 503 and a free connection
(app/db.py, app/singleton.py)."""

from __future__ import annotations

import asyncio
import sqlite3

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout

from app import db, main, singleton
from app.db import get_engine, get_session
from app.main import app

pytestmark = pytest.mark.anyio


class _State(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__(sqlstate)
        self.sqlstate = sqlstate


def test_what_becomes_a_503():
    assert db.unavailable(PoolTimeout("QueuePool limit"))
    assert db.unavailable(OperationalError("x", {}, sqlite3.OperationalError("database is locked")))
    assert not db.unavailable(OperationalError("x", {}, sqlite3.OperationalError("no such table")))
    assert db.unavailable(DBAPIError("x", {}, _State("55P03")))  # lock_timeout
    assert db.unavailable(DBAPIError("x", {}, _State("25006")))  # read-only
    assert not db.unavailable(DBAPIError("x", {}, _State("23505")))


async def test_limits_per_connection_and_none_for_migrations(settings):
    limits = db.connect_options(120)
    assert limits["command_timeout"] == 120
    assert limits["target_session_attrs"] == "read-write"
    assert db.connect_options(0) == {
        "target_session_attrs": "read-write",
        "server_settings": {"jit": "off"},
    }
    pg = settings.model_copy(update={"database_url": "postgresql+asyncpg://u:p@127.0.0.1:1/x"})
    assert db.unlimited(pg).db_command_timeout == 0
    assert get_engine(db.unlimited(pg)) is not get_engine(pg)
    lite = settings.model_copy(update={"database_url": ""})
    assert db.unlimited(lite) is lite


async def test_a_full_pool_is_a_503(client):
    async def full():
        raise PoolTimeout("QueuePool limit of size 5 overflow 10 reached")
        yield  # pragma: no cover

    app.dependency_overrides[get_session] = full
    try:
        r = await client.get("/api/v1/branding")
    finally:
        app.dependency_overrides.pop(get_session)
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "db_unavailable"
    assert r.headers["retry-after"] == "5"


@pytest.mark.pg
async def test_a_statement_that_takes_too_long_frees_its_connection(settings):
    engine = get_engine(settings.model_copy(update={"db_command_timeout": 0.5}))
    try:
        async with engine.connect() as conn:
            with pytest.raises(db.DatabaseUnavailable):
                await conn.execute(text("SELECT pg_sleep(20)"))
            assert conn.invalidated
        async with engine.connect() as conn:
            assert await conn.scalar(text("SELECT 1")) == 1
    finally:
        await engine.dispose()


@pytest.mark.pg
async def test_a_read_only_server_is_not_ready(client, settings):
    """After a failover the address can point at a server that only takes reads."""
    engine = get_engine(settings)
    async with engine.connect() as conn:
        name = await conn.scalar(text("SELECT current_database()"))
        await conn.execute(text(f'ALTER DATABASE "{name}" SET default_transaction_read_only = on'))
        await conn.commit()
    await engine.dispose()
    settings_fast = pytest.MonkeyPatch()
    settings_fast.setattr(db, "CONNECT_RETRY_S", 0.3)
    main._READY_CACHE.clear()
    try:
        r = await client.get("/health/ready")
        assert r.status_code == 503, r.text
        with pytest.raises(db.DatabaseUnavailable):
            async with engine.connect():
                pass
    finally:
        settings_fast.undo()
        main._READY_CACHE.clear()


@pytest.mark.pg
async def test_a_write_on_a_read_only_connection_drops_it(settings):
    engine = get_engine(settings)
    async with engine.connect() as conn:
        await conn.execute(text("SET TRANSACTION READ ONLY"))
        with pytest.raises(DBAPIError) as caught:
            await conn.execute(text("CREATE TABLE nope (id int)"))
        assert db.unavailable(caught.value)
        assert conn.invalidated


@pytest.mark.pg
async def test_a_round_stops_when_its_lock_is_gone(settings, monkeypatch):
    """The downloader queue runs for days in one round. After a restart of PostgreSQL the lock is
    free, so another node could start the same queue: this one has to stop."""
    monkeypatch.setattr(singleton, "WATCH_EVERY_S", 0.1)
    engine = get_engine(settings)
    key = singleton.key_of("long")
    with pytest.raises(singleton.LockLost):
        async with singleton.once(settings, "long") as mine:
            assert mine
            await asyncio.sleep(0.3)  # still there: the round goes on
            async with engine.connect() as conn:
                await conn.execute(
                    text(
                        "SELECT pg_terminate_backend(pid) FROM pg_locks WHERE locktype = 'advisory'"
                        " AND ((classid::bigint << 32) | objid::bigint) = :k"
                    ),
                    {"k": key},
                )
            await asyncio.sleep(10)
    assert singleton.latest(settings, "long")["stopped"]
    async with singleton.once(settings, "long") as again:
        assert again
