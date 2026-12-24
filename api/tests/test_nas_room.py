"""Ruimte tijdens het schrijven via de NAS-protocollen (app/nas/vfs.py, Room)."""

import uuid

import asyncssh
import pytest
from sqlalchemy import update

from app import diskguard
from app.models import User
from app.nas import sftp, vfs
from app.nas.vfs import Room, VfsError
from tests.factories import maker
from tests.test_nas_sftp import (  # noqa: F401
    ACCESS,
    app_password,
    connect,
    free_port,
    rt,
    set_level,
)

pytestmark = pytest.mark.anyio


async def refused(room: Room, size: int) -> None:
    with pytest.raises(VfsError) as e:
        await room.need(size)
    assert e.value.kind == "no_room"


async def test_quota_counts_everything_open(tmp_path):
    owner = uuid.uuid4()
    a, b = Room(tmp_path, owner, quota=100), Room(tmp_path, owner, quota=100)
    await a.need(60)
    await refused(b, 41)
    await b.need(40)
    a.shrink(10)
    await b.need(90)
    del a
    await b.need(100)
    await Room(tmp_path, uuid.uuid4(), quota=100).need(100)  # iemand anders


async def test_disk_and_upload_limit(tmp_path, monkeypatch):
    free = 1000
    monkeypatch.setattr(diskguard, "room", lambda path: free)
    monkeypatch.setattr(vfs, "CHECK_BYTES", 100)
    room = Room(tmp_path, top=5000)
    await room.need(500)
    free = 50
    await room.need(600)  # nog binnen wat gemeten was
    await refused(room, 700)
    free = 10_000
    await refused(room, 5001)
    await room.need(5000)


async def test_sftp_stops_during_the_transfer(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    me = (await client.get(ACCESS, headers=headers)).json()["users"][0]
    login, password = await app_password(client, headers)
    await set_level(client, headers, me["id"], "write")
    async with maker(settings)() as session:
        await session.execute(update(User).values(quota_bytes=100_000))
        await session.commit()
    port = free_port()
    server = await sftp.start(settings, port, "127.0.0.1")
    try:
        async with connect(port, login, password) as conn, conn.start_sftp_client() as c:
            f = await c.open("/groot.bin", "wb")
            await f.write(b"x" * 90_000)
            with pytest.raises(asyncssh.SFTPError):
                await f.write(b"x" * 20_000)
            with pytest.raises(asyncssh.SFTPError):
                await f.truncate(10**12)
            await f.close()
            assert (await c.stat("/groot.bin")).size == 90_000
    finally:
        server.close()
