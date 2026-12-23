"""One upload, several active nodes (app/uploadlease.py).

The nodes share the database and the disk, but not the locks and hashes in memory. Here every
request gets a lock of its own and no hash is remembered, so each request acts as a node of its own.
"""

from __future__ import annotations

import asyncio
import os
import time
import uuid

import anyio
import pytest
from sqlalchemy import func, select, text, update

from app import uploadlease
from app.db import get_engine
from app.models import Node, Upload
from app.routers import uploads
from tests.factories import maker
from tests.test_uploads import (
    PATCH,
    TUS,
    blob_files,
    content,
    create,
    hold,
    root_id,
    send,
    upload_file,
)

pytestmark = [pytest.mark.anyio, pytest.mark.pg]


class NoMemory(dict):
    def __setitem__(self, key, value) -> None:
        pass


@pytest.fixture(autouse=True)
def nodes(monkeypatch):
    monkeypatch.setattr(uploads, "_lock", lambda upload_id: asyncio.Lock())
    monkeypatch.setattr(uploads, "_hashers", NoMemory())


def slow_patch(client, headers, location, offset, first, rest):
    """A PATCH that sends `first`, and `rest` only when told to."""
    sent, go = asyncio.Event(), asyncio.Event()

    async def body():
        yield first
        sent.set()
        await go.wait()
        yield rest

    request = client.patch(
        location, content=body(), headers={**headers, **PATCH, "Upload-Offset": str(offset)}
    )
    return asyncio.create_task(request), sent, go


async def row(settings, location):
    async with maker(settings)() as session:
        return await session.get(Upload, uuid.UUID(location.rsplit("/", 1)[1]))


async def expire_lease(settings) -> None:
    async with maker(settings)() as session:
        await session.execute(
            update(Upload).values(lease_until=text("clock_timestamp() - interval '1 second'"))
        )
        await session.commit()


async def test_second_node_hears_that_the_upload_is_busy(client, admin, settings):
    headers, _ = admin
    data = os.urandom(1000)
    parent = await root_id(client, headers)
    location = (await create(client, headers, parent, "a.bin", 1000)).headers["location"]
    with anyio.fail_after(30):
        first, sent, go = slow_patch(client, headers, location, 0, data[:400], data[400:])
        await sent.wait()
        assert get_engine(settings).pool.checkedout() == 0  # no connection during the transfer
        r = await send(client, headers, location, 0, data)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "upload_busy"
        assert (await client.head(location, headers={**headers, **TUS})).status_code == 200
        go.set()
        r = await first
    assert r.status_code == 204
    assert await content(client, headers, r.headers["platform-node-id"]) == data
    assert (await row(settings, location)).lease is None


async def test_another_node_continues_the_upload(client, admin, settings):
    headers, _ = admin
    data = os.urandom(1000)
    parent = await root_id(client, headers)
    location = (await create(client, headers, parent, "a.bin", 1000)).headers["location"]
    for start, stop in ((0, 300), (300, 700), (700, 1000)):
        r = await send(client, headers, location, start, data[start:stop])
        assert r.status_code == 204
    assert await content(client, headers, r.headers["platform-node-id"]) == data


async def test_lease_of_a_dead_node_ends(client, admin, settings):
    headers, _ = admin
    parent = await root_id(client, headers)
    location = (await create(client, headers, parent, "a.bin", 4)).headers["location"]
    upload_id = uuid.UUID(location.rsplit("/", 1)[1])
    assert await uploadlease._take(settings, upload_id) is not None  # and then the node dies
    assert (await send(client, headers, location, 0, b"data")).status_code == 409
    await expire_lease(settings)
    assert (await send(client, headers, location, 0, b"data")).status_code == 204


async def test_node_that_lost_its_lease_stops_writing(client, admin, settings, monkeypatch):
    monkeypatch.setattr(uploadlease, "RENEW_S", 0.05)
    headers, _ = admin
    data = os.urandom(1000)
    parent = await root_id(client, headers)
    location = (await create(client, headers, parent, "a.bin", 1000)).headers["location"]
    with anyio.fail_after(30):
        first, sent, go = slow_patch(client, headers, location, 0, data[:400], data[400:])
        await sent.wait()
        async with maker(settings)() as session:  # another node took it over
            await session.execute(update(Upload).values(lease=uuid.uuid4()))
            await session.commit()
        await asyncio.sleep(0.3)
        go.set()
        r = await first
    assert r.status_code == 409 and r.json()["detail"]["code"] == "upload_busy"
    assert upload_file(settings, location).read_bytes() == data[:400]
    assert (await row(settings, location)).lease is not None  # that of the other node stays
    await expire_lease(settings)
    r = await send(client, headers, location, 400, data[400:])
    assert await content(client, headers, r.headers["platform-node-id"]) == data


async def test_renewing_keeps_a_long_request_alive(client, admin, settings, monkeypatch):
    monkeypatch.setattr(uploadlease, "LEASE_S", 1.0)
    monkeypatch.setattr(uploadlease, "MARGIN_S", 0.2)
    monkeypatch.setattr(uploadlease, "RENEW_S", 0.2)
    headers, _ = admin
    parent = await root_id(client, headers)
    location = (await create(client, headers, parent, "a.bin", 8)).headers["location"]
    with anyio.fail_after(30):
        first, sent, go = slow_patch(client, headers, location, 0, b"long", b"time")
        await sent.wait()
        await asyncio.sleep(1.6)
        assert (await send(client, headers, location, 0, b"longtime")).status_code == 409
        go.set()
        assert (await first).status_code == 204


async def test_without_the_database_the_lease_ends_on_its_own_clock(settings, monkeypatch):
    lease = uploadlease.Lease(uuid.uuid4(), uuid.uuid4(), time.monotonic() + 0.3)
    monkeypatch.setattr(uploadlease, "RENEW_S", 0.05)

    def unreachable(_settings):
        raise OSError("no database")

    monkeypatch.setattr(uploadlease, "get_engine", unreachable)
    renewing = asyncio.create_task(uploadlease._renew(settings, lease))
    try:
        assert not lease.lost
        await asyncio.sleep(0.4)
        assert lease.lost and not renewing.done()
    finally:
        renewing.cancel()


async def test_two_nodes_finish_the_same_upload_once(client, admin, settings):
    """All bytes are in, but the node stopped before the file was made; several HEADs at once."""
    headers, _ = admin
    parent = await root_id(client, headers)
    location = (await create(client, headers, parent, "a.txt", 5)).headers["location"]
    upload_file(settings, location).write_bytes(b"ready")
    with anyio.fail_after(30):
        answers = await asyncio.gather(
            *(client.head(location, headers={**headers, **TUS}) for _ in range(6))
        )
    assert {r.status_code for r in answers} == {200}
    async with maker(settings)() as session:
        count = select(func.count()).select_from(Node).where(Node.kind == "file")
        assert await session.scalar(count) == 1
    assert len(blob_files(settings)) == 1


async def test_lease_lost_while_finishing_makes_no_file(client, admin, settings, monkeypatch):
    headers, _ = admin
    parent = await root_id(client, headers)
    location = (await create(client, headers, parent, "a.txt", 5)).headers["location"]
    entered, release = hold(monkeypatch, uploads, "room_left")
    with anyio.fail_after(30):
        finishing = asyncio.create_task(send(client, headers, location, 0, b"ready"))
        await entered.wait()
        async with maker(settings)() as session:
            await session.execute(update(Upload).values(lease=uuid.uuid4()))
            await session.commit()
        release.set()
        r = await finishing
    assert r.status_code == 409
    assert upload_file(settings, location).read_bytes() == b"ready"
    assert blob_files(settings) == []
    await expire_lease(settings)
    r = await client.head(location, headers={**headers, **TUS})
    assert await content(client, headers, r.headers["platform-node-id"]) == b"ready"


async def test_cancel_waits_for_the_other_node(client, admin, settings):
    headers, _ = admin
    parent = await root_id(client, headers)
    location = (await create(client, headers, parent, "a.bin", 8)).headers["location"]
    with anyio.fail_after(30):
        first, sent, go = slow_patch(client, headers, location, 0, b"long", b"time")
        await sent.wait()
        cancel = asyncio.create_task(client.delete(location, headers={**headers, **TUS}))
        await asyncio.sleep(0.4)
        assert not cancel.done()
        go.set()
        assert (await first).status_code == 204
        assert (await cancel).status_code == 204
    assert await row(settings, location) is None


async def test_cleanup_leaves_an_upload_that_another_node_receives(client, admin, settings):
    headers, _ = admin
    parent = await root_id(client, headers)
    location = (await create(client, headers, parent, "a.bin", 8)).headers["location"]
    with anyio.fail_after(30):
        first, sent, go = slow_patch(client, headers, location, 0, b"long", b"time")
        await sent.wait()
        async with maker(settings)() as session:
            await session.execute(update(Upload).values(expires_at=text("now() - interval '1 h'")))
            await session.commit()
        assert await uploads.remove_expired(settings) == 0
        go.set()
        assert (await first).status_code == 204


async def test_quota_with_uploads_created_on_several_nodes(client, admin, monkeypatch):
    headers, _ = admin
    user = {"email": "q@example.com", "display_name": "Q", "password": "long-enough-456"}
    r = await client.post("/api/v1/users", json={**user, "quota_bytes": 100}, headers=headers)
    assert r.status_code == 201, r.text
    r = await client.post("/api/v1/auth/login", json=user)
    mine = {"Authorization": f"Bearer {r.json()['access_token']}"}
    parent = await root_id(client, mine)
    monkeypatch.setattr(uploads, "user_lock", lambda user_id: asyncio.Lock())
    answers = await asyncio.gather(
        *(create(client, mine, parent, f"{i}.bin", 60) for i in range(5))
    )
    assert sorted(r.status_code for r in answers)[0] == 201
    assert sum(r.status_code == 201 for r in answers) == 1
