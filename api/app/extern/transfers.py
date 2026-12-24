"""The transfer queue of External storage (plugin `extern`, docs/externe-opslag.md).

Every file or folder on its way to or from a server is a row in `extern_transfer`, so the queue
goes on when the page is closed, after an interruption and after a restart. One runner works
through it (app/singleton.py: on one node at a time in a cluster), a few files at once and at most
PER_CONNECTION on the same connection.

- A folder is a row too. When its turn comes it is made on the other side, and what is in it
  becomes new rows; then the row of the folder goes away.
- From the browser: the file first comes here in pieces (state `receiving`, in the data folder of
  the plugin), then it waits for its turn like everything else.
- Continuing halfway. Up: from what is on the server, if that is really our half file and not what
  stood there before (`target_tag`), and the source is still the same (`source_tag`). Down: into
  a file in the data folder, which only goes to Files when it is complete.
- A server that cannot be reached is tried again after WAITS; what cannot get better by waiting
  (no permission, no space) fails right away. When signing in fails, everything on that connection
  stops: trying again for every file could get the account locked.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import logging
import os
import posixpath
import shutil
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import anyio
import anyio.to_thread
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import diskguard, extern, plugins, singleton
from app.config import Settings
from app.db import get_engine
from app.extern.base import Backend, ExternError, RemoteEntry
from app.models import ExternTransfer, User
from app.nas.vfs import IdVfs, VfsError

log = logging.getLogger("platform.extern")

ACTIVE = ("receiving", "waiting", "running")
MAX_ITEMS = 10_000
MAX_DEPTH = 40
PER_CONNECTION = 2
WAITS = (10, 30, 120, 600, 1800)  # seconds before trying again
RETRY = {"unreachable", "closed", "server", "incomplete"}
# The connection itself is the problem: nothing on it can work
BLOCKED = {"auth", "host_key", "private", "admin_only", "no_connection"}
KEEP_DONE = timedelta(days=7)
KEEP_RECEIVING = timedelta(days=3)
SPARE_S = 30.0
STOP_S = 30.0
IDLE_S = 10.0

wake = asyncio.Event()


class Stopped(Exception):
    """The user paused or removed this transfer."""


class _Failed(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclasses.dataclass
class _Job:
    row: ExternTransfer
    done: int = 0
    stop: bool = False
    stopped_at: float = 0.0
    task: asyncio.Task | None = None

    def add(self, n: int) -> None:
        self.done += n
        if self.stop:
            raise Stopped


def staging(settings: Settings, transfer_id: uuid.UUID) -> Path:
    return plugins.state_dir(settings, "extern") / f"{transfer_id}.part"


def utc(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def _tag(entry: RemoteEntry | None) -> str:
    if entry is None:
        return ""
    return f"{entry.size}:{entry.mtime.timestamp() if entry.mtime else ''}"


def _free(name: str, taken: set[str]) -> str:
    stem, ext = posixpath.splitext(name)
    n = 2
    while f"{stem} ({n}){ext}" in taken:
        n += 1
    return f"{stem} ({n}){ext}"


def _same(size: int, at: datetime | None, other_size: int, other_at: datetime | None) -> bool:
    """`different`: nothing to do when the size is equal and the source is not newer."""
    if size != other_size:
        return False
    return at is None or other_at is None or utc(at) <= utc(other_at)


async def _mkdir(b: Backend, path: str) -> None:
    try:
        await b.mkdir(path)
    except ExternError as e:
        if e.code != "exists":
            raise


async def _stat(b: Backend, path: str) -> RemoteEntry | None:
    try:
        return await b.stat(path)
    except ExternError as e:
        if e.code == "not_found":
            return None
        raise


class Runner:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
        self.jobs: dict[uuid.UUID, _Job] = {}
        # Open connections waiting for the next file: many small files, one login
        self.spare: list[tuple[tuple, Backend, float]] = []

    # -- the round ----------------------------------------------------------------------------

    async def run(self) -> None:
        async with self.maker() as s:
            await s.execute(
                update(ExternTransfer)
                .where(ExternTransfer.state == "running")
                .values(state="waiting")
            )
            await s.commit()
        cleaned = 0.0
        try:
            while True:
                wake.clear()
                if time.monotonic() - cleaned > 3600:
                    await self.cleanup()
                    cleaned = time.monotonic()
                await self.follow()
                waiting = await self.fill()
                await self.trim()
                await self._pause(1.0 if self.jobs else 5.0 if waiting else IDLE_S)
        finally:
            tasks = [j.task for j in self.jobs.values() if j.task]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for _, b, _ in self.spare:
                await extern.close(b)
            self.spare.clear()

    @staticmethod
    async def _pause(seconds: float) -> None:
        try:
            await asyncio.wait_for(wake.wait(), seconds)
        except TimeoutError:
            pass

    async def follow(self) -> None:
        """Write down how far everything is, and stop what the user paused or removed."""
        if not self.jobs:
            return
        asked = list(self.jobs)
        async with self.maker() as s:
            for job in list(self.jobs.values()):
                await s.execute(
                    update(ExternTransfer)
                    .where(ExternTransfer.id == job.row.id)
                    .values(done=max(0, job.done))
                )
            await s.commit()
            running = set(
                await s.scalars(
                    select(ExternTransfer.id).where(
                        ExternTransfer.id.in_(asked), ExternTransfer.state == "running"
                    )
                )
            )
        for key in asked:
            job = self.jobs.get(key)
            if job is None or key in running:
                continue
            if not job.stop:
                job.stop, job.stopped_at = True, time.monotonic()
            elif time.monotonic() - job.stopped_at > STOP_S and job.task:
                job.task.cancel()  # stuck on a server that no longer answers

    async def fill(self) -> bool:
        """Start what may start. Is there still something waiting (now or later)?"""
        async with self.maker() as s:
            state = await plugins.read(s)
            try:
                parallel = int(plugins.options_of(state, "extern").get("parallel") or 3)
            except (TypeError, ValueError):
                parallel = 3
            parallel = min(10, max(1, parallel))
            while len(self.jobs) < parallel:
                count: dict[str, int] = {}
                for j in self.jobs.values():
                    count[j.row.connection_id] = count.get(j.row.connection_id, 0) + 1
                full = [c for c, n in count.items() if n >= PER_CONNECTION]
                row = await s.scalar(
                    select(ExternTransfer)
                    .where(
                        ExternTransfer.state == "waiting",
                        or_(
                            ExternTransfer.next_at.is_(None),
                            ExternTransfer.next_at <= datetime.now(UTC),
                        ),
                        ExternTransfer.connection_id.notin_(full),
                        ExternTransfer.id.notin_(list(self.jobs)),
                    )
                    .order_by(ExternTransfer.created_at, ExternTransfer.path)
                    .limit(1)
                )
                if row is None:
                    break
                row.state, row.error = "running", None
                await s.commit()
                s.expunge(row)
                job = _Job(row, done=row.done)
                self.jobs[row.id] = job
                job.task = asyncio.create_task(self.work(job))
            left = await s.scalar(
                select(ExternTransfer.id).where(ExternTransfer.state == "waiting").limit(1)
            )
        return left is not None

    # -- one transfer -------------------------------------------------------------------------

    async def work(self, job: _Job) -> None:
        row = job.row
        try:
            await self._work(job)
        except (Stopped, asyncio.CancelledError) as e:
            await self._save_progress(job)
            if isinstance(e, asyncio.CancelledError) and not job.stop:
                raise
        except (ExternError, _Failed) as e:
            await self.failed(job, e.code)
        except VfsError as e:
            await self.failed(job, f"files_{e.kind}")
        except (OSError, EOFError, TimeoutError) as e:
            log.info("extern: connection lost (%s)", type(e).__name__)
            await self.failed(job, "unreachable")
        except Exception:  # noqa: BLE001 - the queue goes on
            log.exception("extern: transfer failed")
            await self.failed(job, "server")
        finally:
            self.jobs.pop(row.id, None)
            await self._tidy(row.id)
            wake.set()

    async def _work(self, job: _Job) -> None:
        row = job.row
        async with self.maker() as s:
            user = await s.get(User, row.user_id)
            if user is None or user.disabled_at is not None or user.role == "guest":
                raise _Failed("no_connection")
            try:
                c = await extern.connection(s, self.settings, user.id, row.connection_id)
            except ExternError:
                raise _Failed("no_connection") from None
            c.allow_lan = user.role == "admin"
        if row.direction == "up" and c.readonly:
            raise _Failed("readonly")
        b = await self.take(row.user_id, c)
        fine = False
        try:
            if row.direction == "up":
                await self.up(job, b, c)
            else:
                await self.down(job, b, c)
            fine = True
        except VfsError:
            fine = True  # the connection is still good
            raise
        finally:
            if fine and len(self.spare) < 10:
                self.spare.append((self._key(row.user_id, c), b, time.monotonic()))
            else:
                await extern.close(b)

    @staticmethod
    def _key(user_id: uuid.UUID, c: extern.Connection) -> tuple:
        return (user_id, *dataclasses.astuple(dataclasses.replace(c, host_key="")))

    async def take(self, user_id: uuid.UUID, c: extern.Connection) -> Backend:
        key = self._key(user_id, c)
        for i, (k, b, _) in enumerate(self.spare):
            if k == key:
                del self.spare[i]
                return b
        b = await extern.connect(c)
        seen = str(getattr(b, "seen_host_key", "") or "")
        if seen and not c.host_key:
            async with self.maker() as s:
                await extern.remember_host_key(s, user_id, c.id, seen)
        return b

    async def trim(self) -> None:
        now = time.monotonic()
        old = [x for x in self.spare if now - x[2] > SPARE_S]
        self.spare = [x for x in self.spare if now - x[2] <= SPARE_S]
        for _, b, _ in old:
            await extern.close(b)

    async def up(self, job: _Job, b: Backend, c: extern.Connection) -> None:
        row = job.row
        dest = extern.join(c.path, row.path)
        if row.staged:
            # The folders of an upload from the browser
            parts = extern.clean(row.path).strip("/").split("/")
            folders = parts if row.is_dir else parts[:-1]
            for i in range(len(folders) - row.depth, len(folders)):
                await _mkdir(b, extern.join(c.path, "/".join(folders[: i + 1])))
            if row.is_dir:
                await self.finish(row, "done", 0)
                return
            src = staging(self.settings, row.id)
            if not await anyio.Path(src).exists():
                raise _Failed("source_gone")
            size, tag = row.size, f"staged:{row.size}"
            changed: datetime | None = None
        else:
            if row.node_id is None:
                raise _Failed("source_gone")
            vfs = IdVfs(self.settings, row.user_id, writable=False)
            try:
                entry = await vfs.entry(row.node_id)
                if entry.is_dir:
                    children = [
                        (posixpath.join(row.path, ch.name), ch.is_dir, ch.size, {"node_id": ch.id})
                        for ch in await vfs.children(row.node_id)
                    ]
                    await _mkdir(b, dest)
                    await self.expand(row, children)
                    return
                src, size = await vfs.content_of(row.node_id)
            except VfsError as e:
                raise _Failed("source_gone" if e.kind == "not_found" else f"files_{e.kind}") from e
            tag, changed = f"{size}:{src.name}", entry.mtime
        there = await _stat(b, dest)
        if there is not None and there.is_dir:
            raise ExternError("is_dir")
        offset = 0
        started = row.target_tag is not None
        if started and row.source_tag == tag and there is not None and b.can_resume:
            if _tag(there) != row.target_tag and row.done > 0:
                offset = min(there.size, row.done, size)
        if there is not None and not started:
            if row.on_exists == "skip" or (
                row.on_exists == "different" and _same(size, changed, there.size, there.mtime)
            ):
                await self.finish(row, "skipped", size)
                return
            if row.on_exists == "rename":
                parent, name = posixpath.split(row.path)
                taken = {e.name for e in await b.list(posixpath.dirname(dest))}
                row.path = posixpath.join(parent, _free(name, taken))
                dest, there = extern.join(c.path, row.path), None
        if not offset:
            row.target_tag = _tag(there)
        row.source_tag = tag
        job.done = offset
        await self.note(row, size, offset)
        await b.write(dest, src, offset, job.add)
        now = await _stat(b, dest)
        if now is None or (now.size != size and not (now.size == 0 and size == 0)):
            row.target_tag = None if offset else row.target_tag
            job.done = 0
            raise _Failed("incomplete")
        await self.finish(row, "done", size)

    async def down(self, job: _Job, b: Backend, c: extern.Connection) -> None:
        row = job.row
        if row.folder_id is None:
            raise _Failed("target_gone")
        source = extern.join(c.path, row.path)
        name = posixpath.basename(row.path.rstrip("/")) or c.name
        entry = await b.stat(source)
        vfs = IdVfs(self.settings, row.user_id, writable=True)
        try:
            await vfs.entry(row.folder_id)
        except VfsError as e:
            raise _Failed("target_gone" if e.kind == "not_found" else f"files_{e.kind}") from e
        if entry.is_dir:
            try:
                folder = await vfs.mkdir_in(row.folder_id, name)
            except VfsError as e:
                if e.kind != "exists":
                    raise
                folder = await vfs.lookup(row.folder_id, name)
            children = [
                (posixpath.join(row.path, ch.name), ch.is_dir, ch.size, {"folder_id": folder.id})
                for ch in await b.list(source)
            ]
            await self.expand(row, children)
            return
        tag = _tag(entry)
        part = staging(self.settings, row.id)
        have = (await anyio.Path(part).stat()).st_size if await anyio.Path(part).exists() else 0
        offset = have if row.source_tag == tag and have <= entry.size else 0
        if row.source_tag is None:
            try:
                there = await vfs.lookup(row.folder_id, name)
            except VfsError as e:
                if e.kind != "not_found":
                    raise
                there = None
            if there is not None and not there.is_dir:
                if row.on_exists == "skip" or (
                    row.on_exists == "different"
                    and _same(entry.size, entry.mtime, there.size, there.mtime)
                ):
                    await self.finish(row, "skipped", entry.size)
                    return
        limit = self.settings.max_upload_bytes
        if limit and entry.size > limit:
            raise _Failed("files_no_room")
        if entry.size - offset > await anyio.to_thread.run_sync(diskguard.room, part.parent):
            raise _Failed("files_no_room")
        row.source_tag = tag
        job.done = offset
        await self.note(row, entry.size, offset)
        room = await anyio.to_thread.run_sync(diskguard.room, part.parent)
        async with await anyio.open_file(part, "ab" if offset else "wb") as f:
            # Closed right here when it stops halfway, not whenever the generator is collected
            async with contextlib.aclosing(b.read(source, offset)) as chunks:  # type: ignore[type-var]
                async for chunk in chunks:
                    await f.write(chunk)
                    job.add(len(chunk))
                    if job.done - offset > room:  # a server that sends more than it said
                        raise _Failed("files_no_room")
        if job.done != entry.size:
            row.source_tag = None if job.done > entry.size else row.source_tag
            raise _Failed("incomplete")
        if row.on_exists == "rename":
            taken = {e.name for e in await vfs.children(row.folder_id)}
            if name in taken:
                name = _free(name, taken)
        tmp = vfs.new_temp()
        try:
            await anyio.to_thread.run_sync(shutil.move, part, tmp)
            target = await vfs.create_in(row.folder_id, name, exclusive=False)
            await vfs.replace(target.id, tmp)
        except BaseException:
            # Keep what came in, for when there is room again
            if await anyio.Path(tmp).exists():
                await anyio.to_thread.run_sync(shutil.move, tmp, part)
            raise
        await self.finish(row, "done", entry.size)

    # -- writing down ---------------------------------------------------------------------------

    async def note(self, row: ExternTransfer, size: int, done: int) -> None:
        row.size = size
        async with self.maker() as s:
            await s.execute(
                update(ExternTransfer)
                .where(ExternTransfer.id == row.id)
                .values(path=row.path, size=size, done=done, source_tag=row.source_tag,
                        target_tag=row.target_tag)
            )  # fmt: skip
            await s.commit()

    async def _save_progress(self, job: _Job) -> None:
        async with self.maker() as s:
            await s.execute(
                update(ExternTransfer)
                .where(ExternTransfer.id == job.row.id)
                .values(done=max(0, job.done))
            )
            await s.commit()

    async def finish(self, row: ExternTransfer, state: str, size: int) -> None:
        if row.id in self.jobs:
            self.jobs[row.id].done = size
        async with self.maker() as s:
            await s.execute(
                update(ExternTransfer)
                .where(ExternTransfer.id == row.id)
                .values(state=state, size=size, done=size, error=None, next_at=None,
                        finished_at=datetime.now(UTC))
            )  # fmt: skip
            await s.commit()

    async def expand(self, row: ExternTransfer, children: list[tuple]) -> None:
        if row.depth >= MAX_DEPTH:
            raise _Failed("too_deep")
        async with self.maker() as s:
            # Paused or removed in the meantime: then the folder stays, or everything goes
            alive = await s.scalar(
                select(ExternTransfer.state).where(ExternTransfer.id == row.id).with_for_update()
            )
            if alive != "running":
                raise Stopped
            have = await s.scalar(
                select(func.count())
                .select_from(ExternTransfer)
                .where(ExternTransfer.batch == row.batch)
            )
            if (have or 0) + len(children) > MAX_ITEMS:
                raise _Failed("too_many_items")
            for path, is_dir, size, extra in children:
                s.add(
                    ExternTransfer(
                        user_id=row.user_id,
                        connection_id=row.connection_id,
                        batch=row.batch,
                        direction=row.direction,
                        path=path,
                        is_dir=is_dir,
                        depth=row.depth + 1,
                        on_exists=row.on_exists,
                        size=size,
                        created_at=row.created_at,
                        **extra,
                    )
                )
            await s.execute(delete(ExternTransfer).where(ExternTransfer.id == row.id))
            await s.commit()

    async def failed(self, job: _Job, code: str) -> None:
        row = job.row
        if job.stop:
            await self._save_progress(job)
            return
        # Got further than last time: the counter starts again
        tries = 1 if job.done > row.done else row.tries + 1
        again = code in RETRY and tries <= len(WAITS)
        values = {
            "state": "waiting" if again else "failed",
            "error": code,
            "tries": tries,
            "done": max(0, job.done),
            "source_tag": row.source_tag,
            "target_tag": row.target_tag,
            "next_at": datetime.now(UTC) + timedelta(seconds=WAITS[tries - 1]) if again else None,
        }
        async with self.maker() as s:
            await s.execute(
                update(ExternTransfer)
                .where(ExternTransfer.id == row.id, ExternTransfer.state == "running")
                .values(**values)
            )
            if code in BLOCKED:
                await s.execute(
                    update(ExternTransfer)
                    .where(
                        ExternTransfer.user_id == row.user_id,
                        ExternTransfer.connection_id == row.connection_id,
                        ExternTransfer.state == "waiting",
                    )
                    .values(state="failed", error=code)
                )
            await s.commit()

    async def _tidy(self, transfer_id: uuid.UUID) -> None:
        """The local file goes when the transfer is done or removed."""
        async with self.maker() as s:
            state = await s.scalar(
                select(ExternTransfer.state).where(ExternTransfer.id == transfer_id)
            )
        if state in (None, "done", "skipped"):
            await anyio.Path(staging(self.settings, transfer_id)).unlink(missing_ok=True)

    async def cleanup(self) -> None:
        """Old finished rows, uploads that never came in completely, files without a row."""
        now = datetime.now(UTC)
        async with self.maker() as s:
            await s.execute(
                delete(ExternTransfer).where(
                    ExternTransfer.state.in_(("done", "skipped")),
                    ExternTransfer.finished_at < now - KEEP_DONE,
                )
            )
            await s.execute(
                delete(ExternTransfer).where(
                    ExternTransfer.state == "receiving",
                    ExternTransfer.created_at < now - KEEP_RECEIVING,
                )
            )
            await s.commit()
            known = {
                f"{i}.part"
                for i in await s.scalars(
                    select(ExternTransfer.id).where(
                        ExternTransfer.state.notin_(("done", "skipped"))
                    )
                )
            }
        folder = plugins.state_dir(self.settings, "extern")

        def sweep() -> None:
            if not folder.is_dir():
                return
            for entry in os.scandir(folder):
                if entry.name.endswith(".part") and entry.name not in known:
                    # A new upload may have come in after the question to the database
                    if time.time() - entry.stat().st_mtime > 3600:
                        Path(entry.path).unlink(missing_ok=True)

        await anyio.to_thread.run_sync(sweep)


async def counts(session: AsyncSession, user_id: uuid.UUID) -> dict[str, dict[str, int]]:
    rows = await session.execute(
        select(
            ExternTransfer.state,
            func.count(),
            func.coalesce(func.sum(ExternTransfer.size), 0),
            func.coalesce(func.sum(ExternTransfer.done), 0),
        )
        .where(ExternTransfer.user_id == user_id)
        .group_by(ExternTransfer.state)
    )
    return {st: {"count": n, "size": int(size), "done": int(done)} for st, n, size, done in rows}


async def loop(settings: Settings) -> None:
    """The task of the plugin: the queue, on one node at a time, until it is cancelled."""
    while True:
        try:
            async with singleton.once(settings, "extern-queue") as mine:
                if mine:
                    await Runner(settings).run()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - again next time
            log.exception("extern: queue stopped")
        await asyncio.sleep(10)
