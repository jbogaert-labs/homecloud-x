"""Cleaning up blobs while another active node receives the same content (app/bloblock.py).

Two nodes share the database and the disk but not the locks in memory (BlobStore.lock and the one
per owner). Here every use gets a lock of its own, so each task acts as a node of its own.
"""

from __future__ import annotations

import asyncio
import hashlib

import anyio
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import bloblock, previews
from app.dbgate import BoostLock
from app.models import Blob, Node, User
from app.routers import files
from app.routers.files import collect_garbage, place_file
from app.storage import BlobStore
from tests.factories import create_blob, create_user, maker

pytestmark = [pytest.mark.anyio, pytest.mark.pg]

DATA = b"the same content on two nodes"
SHA = hashlib.sha256(DATA).hexdigest()


@pytest.fixture
def nodes(monkeypatch):
    """No locks in memory that the tasks share: not of the blobs, not of the owner."""
    monkeypatch.setattr(BlobStore, "lock", property(lambda self: BoostLock()))
    monkeypatch.setattr(files, "user_lock", lambda user_id: BoostLock())


@pytest.fixture
async def owner(settings) -> User:
    async with maker(settings)() as session:
        user = await create_user(session, "nodes@example.com")
        await session.commit()
        return user


async def orphan(settings, data: bytes = DATA) -> str:
    """Content that is on disk but that no file refers to."""
    async with maker(settings)() as session:
        blob = await create_blob(session, data, blobs=BlobStore(settings.blob_dir))
        await session.commit()
        return blob.sha256


async def place(settings, owner: User, name: str) -> Node:
    blobs = BlobStore(settings.blob_dir)
    source = settings.data_dir / f"in-{name}"
    source.write_bytes(DATA)
    async with maker(settings)() as session:
        user = await session.get(User, owner.id)
        parent = await session.get(Node, owner.root_id)
        return await place_file(
            session, blobs, user, parent, name, "rename", SHA, len(DATA), source, actor=user
        )


async def collect(settings) -> None:
    async with maker(settings)() as session:
        await collect_garbage(session, BlobStore(settings.blob_dir))


async def refs(settings, sha: str = SHA) -> int | None:
    async with maker(settings)() as session:
        return await session.scalar(select(Blob.ref_count).where(Blob.sha256 == sha))


def on_disk(settings) -> bytes | None:
    path = BlobStore(settings.blob_dir).path(SHA)
    return path.read_bytes() if path.exists() else None


async def test_upload_during_the_cleanup_keeps_its_content(settings, owner, nodes, monkeypatch):
    """Node A is between "row deleted" and "file deleted" when node B receives the same content."""
    await orphan(settings)
    deleting, go = asyncio.Event(), asyncio.Event()
    real = BlobStore.delete

    async def slow(self, sha):
        deleting.set()
        await go.wait()
        await real(self, sha)

    monkeypatch.setattr(BlobStore, "delete", slow)
    with anyio.fail_after(30):
        cleaning = asyncio.create_task(collect(settings))
        await deleting.wait()
        placing = asyncio.create_task(place(settings, owner, "b.txt"))
        await asyncio.sleep(0.3)
        assert not placing.done()  # waits for the cleanup
        go.set()
        await cleaning
        await placing
    assert on_disk(settings) == DATA
    assert await refs(settings) == 1


async def test_cleanup_skips_content_that_is_being_added(settings, owner, nodes, monkeypatch):
    await orphan(settings)
    placed, go = asyncio.Event(), asyncio.Event()
    real = BlobStore.adopt

    async def slow(self, path, sha, **kw):
        result = await real(self, path, sha, **kw)
        placed.set()
        await go.wait()
        return result

    monkeypatch.setattr(BlobStore, "adopt", slow)
    with anyio.fail_after(30):
        placing = asyncio.create_task(place(settings, owner, "b.txt"))
        await placed.wait()
        await collect(settings)  # done although the upload still holds the lock
        assert not placing.done()
        go.set()
        await placing
    assert on_disk(settings) == DATA
    assert await refs(settings) == 1


async def test_stale_file_does_not_replace_the_upload(settings, owner, nodes):
    """The mount of this node may still show a file that another node just deleted. Without a row
    the upload always puts its own file there."""
    path = BlobStore(settings.blob_dir).main_path(SHA)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"stale")
    await place(settings, owner, "b.txt")
    assert on_disk(settings) == DATA


async def test_failed_upload_leaves_the_content_of_another_node(
    settings, owner, nodes, monkeypatch
):
    """Node A placed the file, but its commit fails; before A takes the file back, node B placed
    the same content and found the file of A."""
    armed, waiting, go = False, asyncio.Event(), asyncio.Event()
    real_adopt, real_commit, real_hold = BlobStore.adopt, AsyncSession.commit, bloblock.hold

    async def adopt(self, path, sha, **kw):
        nonlocal armed
        result = await real_adopt(self, path, sha, **kw)
        armed = path.name == "in-a.txt"
        return result

    async def commit(self):
        nonlocal armed
        if armed:
            armed = False
            monkeypatch.setattr(bloblock, "hold", late)
            raise RuntimeError("connection lost")
        return await real_commit(self)

    async def late(session, sha):
        monkeypatch.setattr(bloblock, "hold", real_hold)
        waiting.set()
        await go.wait()
        await real_hold(session, sha)

    monkeypatch.setattr(BlobStore, "adopt", adopt)
    monkeypatch.setattr(AsyncSession, "commit", commit)
    with anyio.fail_after(30):
        failing = asyncio.create_task(place(settings, owner, "a.txt"))
        await waiting.wait()
        await place(settings, owner, "b.txt")
        go.set()
        with pytest.raises(RuntimeError):
            await failing
    assert on_disk(settings) == DATA
    assert await refs(settings) == 1
    # The upload of A can be tried again
    assert (settings.data_dir / "in-a.txt").read_bytes() == DATA


async def test_failed_delete_is_done_the_next_round(settings, nodes, monkeypatch):
    await orphan(settings)

    async def broken(self, sha):
        raise OSError("mount is gone")

    with monkeypatch.context() as m:
        m.setattr(BlobStore, "delete", broken)
        with pytest.raises(OSError):
            await collect(settings)
    assert await refs(settings) == 0  # still known, so not forgotten on disk
    await collect(settings)
    assert await refs(settings) is None
    assert on_disk(settings) is None


async def test_two_nodes_clean_up_at_once(settings, nodes, monkeypatch):
    monkeypatch.setattr(files, "COLLECT_CHUNK", 7)
    shas = [await orphan(settings, f"blob {i}".encode()) for i in range(40)]
    seen: list[str] = []
    real = previews.discard

    async def discard(blobs, sha):
        seen.append(sha)
        await real(blobs, sha)

    monkeypatch.setattr(previews, "discard", discard)
    with anyio.fail_after(30):
        await asyncio.gather(collect(settings), collect(settings))
    assert sorted(seen) == sorted(shas)  # each one once
    async with maker(settings)() as session:
        assert await session.scalar(select(func.count()).select_from(Blob)) == 0


async def test_many_uploads_and_cleanups_together(settings, owner, nodes):
    """Placing and throwing away the same content over and over from several nodes."""

    async def one(i: int) -> None:
        for n in range(6):
            node = await place(settings, owner, f"{i}-{n}.txt")
            assert on_disk(settings) == DATA
            async with maker(settings)() as session:
                await session.execute(
                    update(Blob).where(Blob.sha256 == SHA).values(ref_count=Blob.ref_count - 1)
                )
                await session.delete(await session.get(Node, node.id))
                await session.commit()
            await collect(settings)

    with anyio.fail_after(90):
        await asyncio.gather(*(one(i) for i in range(4)))
        await collect(settings)
    assert await refs(settings) is None
    assert on_disk(settings) is None
