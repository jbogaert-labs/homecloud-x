"""A real dump and restore on PostgreSQL: pg_dump -Fc into an empty database, as in the cluster.

The restored database must have the same rows, indexes, triggers and sequences, and the app must
be able to write in it."""

from __future__ import annotations

import re
import shutil
import subprocess

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import make_url

from app.config import Settings
from app.db import get_engine
from app.migrate import upgrade
from tests.conftest import _pg_database
from tests.factories import create_file, create_folder, create_user, maker

pytestmark = [pytest.mark.anyio, pytest.mark.pg]

SCHEMA = {
    "indexes": "SELECT indexdef FROM pg_indexes WHERE schemaname = 'public' ORDER BY 1",
    "triggers": "SELECT pg_get_triggerdef(oid) FROM pg_trigger WHERE NOT tgisinternal ORDER BY 1",
    "sequences": "SELECT sequencename, last_value FROM pg_sequences ORDER BY 1",
    # A CHECK comes back with other parentheses and casts, so of that one only the name
    "constraints": "SELECT conrelid::regclass::text, conname, CASE WHEN contype <> 'c' "
    "THEN pg_get_constraintdef(oid) END FROM pg_constraint "
    "WHERE connamespace = 'public'::regnamespace ORDER BY 1, 2",
}


def _run(tool: str, url: str, *args: str, data: bytes = b"") -> bytes:
    u = make_url(url)
    dsn = f"postgresql://{u.username}:{u.password}@{u.host}:{u.port or 5432}/{u.database}"
    done = subprocess.run([tool, *args, "-d", dsn], input=data, capture_output=True, timeout=120)
    assert done.returncode == 0, done.stderr.decode()
    return done.stdout


def _version() -> int:
    out = subprocess.run(["pg_dump", "--version"], capture_output=True, text=True).stdout
    return int(re.search(r"(\d+)", out)[1])


async def _state(settings: Settings) -> dict[str, list]:
    async with get_engine(settings).connect() as conn:
        out = {name: list(await conn.execute(sa.text(q))) for name, q in SCHEMA.items()}
        tables = await conn.scalars(
            sa.text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
        )
        for table in list(tables):
            rows = await conn.execute(sa.text(f'SELECT t::text FROM "{table}" t ORDER BY 1'))
            out[table] = list(rows)
    return out


async def test_dump_and_restore(settings, tmp_path):
    if not (shutil.which("pg_dump") and shutil.which("pg_restore")):
        pytest.skip("needs pg_dump and pg_restore")
    async with get_engine(settings).connect() as conn:
        server = int(await conn.scalar(sa.text("SHOW server_version_num"))) // 10000
    if _version() < server:
        pytest.skip(f"pg_dump is older than the server ({server})")
    async with maker(settings)() as s:
        user = await create_user(s, "dump@example.com")
        folder = await create_folder(s, user, name="Map")
        await create_file(s, user, name="a.txt", parent_id=folder.id)
        await s.commit()
    before = await _state(settings)
    assert before["node"] and before["blob"] and before["triggers"]
    dump = _run("pg_dump", settings.db_url, "-Fc")

    name = make_url(settings.db_url).database + "_r"
    url = await _pg_database(name)
    other = Settings(data_dir=tmp_path / "restored", database_url=url)
    try:
        _run("pg_restore", url, "--no-owner", "--exit-on-error", data=dump)
        assert await _state(other) == before
        await upgrade(other)  # nothing left to do
        async with maker(other)() as s:
            user = await create_user(s, "after@example.com")
            folder = await create_folder(s, user, name="M")
            await create_file(s, user, name="b.txt", parent_id=folder.id)
            await s.commit()
    finally:
        await get_engine(other).dispose()
        await _pg_database(name, drop=True)
