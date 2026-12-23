"""The per-user storage counter (migration 0075, app/usage_counter.py): the triggers keep
user_usage equal to the sum that usage.user_usage() counts, through uploads, new versions, the
trash, removed versions, another owner and a removed user, on SQLite and PostgreSQL."""

import importlib
import uuid

import pytest
from alembic import command
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import usage_counter
from app.db import get_engine
from app.models import Node, UsageCounter, User
from app.usage import UserUsage, count_usage, user_usage
from tests.test_files import new_user, put, root
from tests.test_migration_0006 import migrate
from tests.test_migration_0007 import settings_at
from tests.test_trash import trash_it

pytestmark = pytest.mark.anyio

MIGRATION = importlib.import_module("migrations.versions.0075_user_usage")


async def _check(settings) -> dict:
    """The counter row of every user equals what count_usage() sums from the files; returns
    used_bytes per user."""
    async with AsyncSession(get_engine(settings)) as session:
        counted = await count_usage(session)
        users = (await session.scalars(select(User.id))).all()
        rows = {r.user_id: r for r in await session.scalars(select(UsageCounter))}
        via_api = await user_usage(session)
    assert set(rows) == set(users)
    for u in users:
        want = counted.get(u, UserUsage())
        r = rows[u]
        got = UserUsage(
            files_bytes=r.files_bytes,
            trash_bytes=r.trash_bytes,
            versions_bytes=r.versions_bytes,
            file_count=r.file_count,
        )
        assert got == want, u
        assert via_api.get(u, UserUsage()) == want
    return {u: counted.get(u, UserUsage()).used_bytes for u in users}


async def test_counter_follows_every_change(client, admin, settings):
    jonas, _ = admin
    me = (await client.get("/api/v1/auth/me", headers=jonas)).json()
    top = (await root(client, jonas))["folder"]["id"]
    a = (await put(client, jonas, top, "a.txt", b"a" * 100)).json()
    await put(client, jonas, top, "b.txt", b"b" * 50)
    # A new version: the old content stays as a version and still counts
    await put(client, jonas, top, "a.txt", b"A" * 70, conflict="replace")
    kept = await _check(settings)
    assert me["used_bytes"] == 0
    assert (await client.get("/api/v1/auth/me", headers=jonas)).json()["used_bytes"] == 220
    # In the trash it still counts; emptying the trash removes the file and its versions
    await trash_it(client, jonas, a["id"])
    await _check(settings)
    assert (await client.delete("/api/v1/trash", headers=jonas)).status_code == 200
    kept = await _check(settings)
    assert sorted(kept.values()) == [50]
    # A folder with a file in the trash and back: the file moves between files and trash
    folder = (
        await client.post(f"/api/v1/files/{top}/folders", json={"name": "Map"}, headers=jonas)
    ).json()["id"]
    await put(client, jonas, folder, "d.txt", b"d" * 10)
    await trash_it(client, jonas, folder)
    await _check(settings)
    r = await client.post(f"/api/v1/files/{folder}/restore", headers=jonas)
    assert r.status_code in (200, 204), r.text
    await _check(settings)

    # Another user, and a file that changes owner together with its versions
    eva = await new_user(client, jonas, "eva@example.nl")
    eva_top = (await root(client, eva))["folder"]["id"]
    c = (await put(client, eva, eva_top, "c.txt", b"c" * 30)).json()
    await put(client, eva, eva_top, "c.txt", b"C" * 40, conflict="replace")
    await _check(settings)
    async with AsyncSession(get_engine(settings)) as session:
        jonas_id = await session.scalar(select(User.id).where(User.email == "jonas@example.nl"))
        await session.execute(
            update(Node).where(Node.id == uuid.UUID(c["id"])).values(owner_id=jonas_id)
        )
        await session.execute(update(Node).where(Node.id == uuid.UUID(c["id"])).values(size=45))
        await session.commit()
    await _check(settings)
    # A removed user loses his row (his files go with him: ON DELETE CASCADE)
    async with AsyncSession(get_engine(settings)) as session:
        await session.execute(text('DELETE FROM "user" WHERE email = :e'), {"e": "eva@example.nl"})
        await session.commit()
    await _check(settings)


async def test_migration_fills_the_counter_and_goes_back(tmp_path):
    settings = settings_at(tmp_path, "db")
    await migrate(settings, command.upgrade, "0074")
    async with AsyncSession(get_engine(settings)) as session:
        session.add(
            User(
                email="x@example.com",
                display_name="x",
                password_hash="x",
                role="user",
                quota_bytes=0,
            )
        )
        await session.commit()
    await migrate(settings, command.upgrade, "head")
    assert len(await _check(settings)) == 1
    await migrate(settings, command.downgrade, "0074")
    await migrate(settings, command.upgrade, "head")
    await _check(settings)


def test_the_migration_holds_the_current_triggers():
    """0075 has a frozen copy of the SQL; a change in usage_counter needs a new migration."""
    assert list(MIGRATION.SQLITE_CREATE) == usage_counter.create_sql("sqlite")
    assert list(MIGRATION.PG_CREATE) == usage_counter.create_sql("postgresql")
    assert list(MIGRATION.SQLITE_DROP) == usage_counter.drop_sql("sqlite")
    assert list(MIGRATION.PG_DROP) == usage_counter.drop_sql("postgresql")
    assert MIGRATION.RECOUNT == usage_counter.RECOUNT
