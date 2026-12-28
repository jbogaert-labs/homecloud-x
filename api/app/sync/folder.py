"""Eén gedeelde map in de motor: scannen (wat veranderde er in het platform), vergelijken met de
andere apparaten (de globale stand) en ophalen wat nodig is (docs/synchroniseren.md).

Zoals Syncthing:
- Elke wijziging krijgt een nieuwe versievector (onze teller = de tijd) en een volgnummer; de
  andere apparaten krijgen wat na hun laatste volgnummer kwam.
- De globale versie van een pad is de nieuwste vector; bij gelijktijdige wijzigingen wint de
  jongste wijziging. Het verliezende bestand blijft als
  "naam.sync-conflict-JJJJMMDD-UUMMSS-APPARAAT.ext". Syncthing 2 laat ook een verwijdering
  winnen als die de jongste is; Syncthing 1 laat een wijziging altijd winnen van een
  verwijdering. Wij volgen per map wat de apparaten van die map doen (Engine.newest_wins).
- Ophalen gaat per blok, met de SHA-256 van elk blok gecontroleerd. Blokken die we al hebben
  (een vorige versie van hetzelfde bestand), en hele bestanden met dezelfde blokken (verplaatst
  of gekopieerd), komen niet over het netwerk.
- Gelijke inhoud met een andere versie (bv. dezelfde bestanden al aan beide kanten) wordt geen
  conflict: alleen de versie en de tijd worden overgenomen.

Anders dan Syncthing: verwijderen gaat naar de prullenbak en vervangen houdt de oude inhoud als
versie (versiebeheer staat dus altijd aan, met de gewone Versies en Prullenbak). Rechten worden
niet toegepast. A symlink does not exist in Files: it stays in the index only, so that the other
devices of the folder still get it from us. Files stores a name without the spaces around it;
the devices keep their own spelling (Folder._aliases).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import random
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import anyio
import anyio.to_thread
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db import get_engine
from app.models import SyncFile, SyncFolder
from app.sync import proto, store
from app.sync.conn import ConnError
from app.sync.fs import EMPTY_SHA, Fs, FsError, Item, from_ns, same_time, to_ns
from app.sync.ident import short_text
from app.sync.ignore import Matcher

if TYPE_CHECKING:
    from app.sync.engine import Engine

log = logging.getLogger("platform.sync")

LOCAL = store.LOCAL
COMMIT_EVERY = 500
# Blokken tegelijk onderweg per bestand
WINDOW = 16
RETRY_S = 60.0
MAX_ERRORS = 200
# A deletion that every device knows about is forgotten after this long, like Syncthing 2
FORGET_S = 10920 * 3600
FORGET_EVERY_S = 24 * 3600


class Retry(Exception):
    """Nu niet; opnieuw na een scan (het platform veranderde sinds de vorige scan)."""


class Waiting(Exception):
    """Geen verbonden apparaat met deze versie."""


@dataclass
class Config:
    pk: uuid.UUID
    user_id: uuid.UUID
    id: str
    label: str
    node_id: uuid.UUID | None
    type: str
    devices: list[str]
    paused: bool
    rescan_s: int
    ignore_delete: bool
    ignore: str
    max_conflicts: int
    order: str
    index_id: int
    requested: str | None = None
    # Apparaten die de map alleen versleuteld krijgen, met hun wachtwoord (app/sync/crypt.py)
    passwords: dict[str, str] = field(default_factory=dict)

    def same_setup(self, other: Config) -> bool:
        """Verandert er iets waarvoor de motor de map opnieuw moet opzetten?"""
        return (self.node_id, self.user_id, self.index_id) == (
            other.node_id,
            other.user_id,
            other.index_id,
        )


@dataclass
class Need:
    name: str
    glob: store.Row
    local: store.Row | None
    holders: list[str]


@dataclass
class Plan:
    need: list[Need] = field(default_factory=list)
    summary: store.Summary = field(default_factory=store.Summary)
    globals: dict[str, store.Row] = field(default_factory=dict)
    local: dict[str, store.Row] = field(default_factory=dict)
    # Global versions that an ignore pattern keeps out of Files (Folder._skip_ignored)
    ignored: list[store.Row] = field(default_factory=list)
    # Deletions that every device has known about for a long time (Folder._forget)
    forget: list[str] = field(default_factory=list)


def conflict_name(name: str, by: int, now: datetime | None = None) -> str:
    """name.sync-conflict-20251231-235959-ABCDEFG.ext, zoals Syncthing (filepath.Ext)."""
    now = now or datetime.now(UTC)
    dot = name.rfind(".")
    stem, ext = (name[:dot], name[dot:]) if dot >= 0 else (name, "")
    return f"{stem}.sync-conflict-{now:%Y%m%d-%H%M%S}-{short_text(by) or 'PLATFRM'}{ext}"


def hash_blocks(path: Path, block_size: int, size: int) -> bytes:
    out = bytearray()
    total = 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(block_size)
            if not chunk:
                break
            total += len(chunk)
            out += hashlib.sha256(chunk).digest()
    if total != size:
        raise OSError(f"grootte {total} in plaats van {size}")
    return bytes(out) or store.EMPTY_HASH


def read_at(path: Path, offset: int, size: int) -> bytes:
    with open(path, "rb") as f:
        f.seek(offset)
        return f.read(size)


def wins(a: store.Row, b: store.Row, newest: bool = False) -> bool:
    """WinsConflict van Syncthing op twee lichte regels. newest: the rule of Syncthing 2 (the
    newest change wins, a deletion too); otherwise that of Syncthing 1 (a change always wins
    from a deletion)."""
    if not newest and a.deleted != b.deleted:
        return not a.deleted
    if (a.modified_s, a.modified_ns) != (b.modified_s, b.modified_ns):
        return (a.modified_s, a.modified_ns) > (b.modified_s, b.modified_ns)
    return proto.compare(a.version, b.version) == proto.CONCURRENT_GREATER


def global_of(entries: dict[str, store.Row], newest: bool = False) -> store.Row | None:
    best: store.Row | None = None
    for row in entries.values():
        if not row.valid:
            continue
        if best is None:
            best = row
            continue
        order = proto.compare(row.version, best.version)
        if order == proto.GREATER or (proto.concurrent(order) and wins(row, best, newest)):
            best = row
    return best


def edged(name: str) -> bool:
    """Has a part of this path spaces in front of it or behind it? Files stores it without."""
    return any(part != part.strip() for part in name.split("/"))


def resume(path: Path, hashes: list[bytes], block_size: int, digest) -> int:
    """How many blocks of an earlier attempt are in path already. Each one is checked against
    its hash and goes into digest; whatever follows the last good one is cut off."""
    good = size = 0
    try:
        f = open(path, "r+b")  # noqa: SIM115 - closed below
    except FileNotFoundError:
        return 0
    with f:
        for h in hashes:
            data = f.read(block_size)
            if not data or hashlib.sha256(data).digest() != h:
                break
            digest.update(data)
            good += 1
            size += len(data)
        f.truncate(size)
    return good


def have(row: store.Row | None, glob: store.Row) -> bool:
    """Heeft dit apparaat (row) de globale versie (of hoeft het niets te doen)?"""
    if row is None:
        return glob.deleted
    if row.deleted and glob.deleted:
        return True
    order = proto.compare(row.version, glob.version)
    if order == proto.EQUAL:
        return True
    # Een eigen wijziging in een map die alleen ontvangt, bovenop de globale versie
    return row.local_changed and order == proto.GREATER


def info_of(row: store.Row, **changes) -> proto.FileInfo:
    fi = proto.FileInfo(
        name=row.name, type=row.type, size=row.size, permissions=row.permissions,
        modified_s=row.modified_s, modified_ns=row.modified_ns, modified_by=row.modified_by,
        deleted=row.deleted, invalid=row.invalid, no_permissions=row.no_permissions,
        version=dict(row.version), sequence=row.sequence, block_size=row.block_size,
    )  # fmt: skip
    for k, v in changes.items():
        setattr(fi, k, v)
    return fi


def depth(name: str) -> int:
    return name.count("/")


ORDERS: dict[str, Callable[[Need], object]] = {
    "alphabetic": lambda n: n.name,
    "smallestFirst": lambda n: n.glob.size,
    "largestFirst": lambda n: -n.glob.size,
    "oldestFirst": lambda n: (n.glob.modified_s, n.glob.modified_ns),
    "newestFirst": lambda n: (-n.glob.modified_s, -n.glob.modified_ns),
}


class Folder:
    def __init__(self, engine: Engine, cfg: Config) -> None:
        self.engine = engine
        self.cfg = cfg
        self.fs = Fs(engine.settings, cfg.user_id)
        self.matcher = Matcher(cfg.ignore)
        self._maker = async_sessionmaker(get_engine(engine.settings), expire_on_commit=False)
        self.lock = asyncio.Lock()
        self.seq = 0
        self.scanned = False
        self.state = "idle"
        self.error = ""
        self.errors: dict[str, str] = {}
        self.summary = store.Summary()
        self.need_list: list[dict] = []
        self.last_scan: float | None = None
        self.last_pull: float | None = None
        self.current: dict | None = None
        self.wake_scan = asyncio.Event()
        self.wake_pull = asyncio.Event()
        # Wie op een nieuwe index wacht (de verzenders), krijgt dit; elke wijziging zet hem en
        # maakt een nieuwe
        self.changed = asyncio.Event()
        self._dirs: dict[str, uuid.UUID] = {}
        # Which path of the devices an item in Files belongs to, and our index, during a pull
        self._owners: dict[uuid.UUID, str] = {}
        self._local: dict[str, store.Row] = {}
        self._forgot_at = 0.0
        # Apparaten waarmee deze map niet synchroniseert, met de reden (engine.Engine._refusal)
        self.refused: dict[str, str] = {}

    @property
    def me(self) -> int:
        return self.engine.me

    @property
    def newest(self) -> bool:
        """Does the newest change win a conflict here, even when it is a deletion?"""
        return self.engine.newest_wins(self.cfg)

    def configure(self, cfg: Config) -> None:
        self.cfg = cfg
        if cfg.ignore != self.matcher.text:
            self.matcher = Matcher(cfg.ignore)
            self.wake_scan.set()

    def next_seq(self) -> int:
        self.seq += 1
        return self.seq

    def announce(self) -> None:
        old, self.changed = self.changed, asyncio.Event()
        old.set()

    async def init(self) -> None:
        async with self._maker() as session:
            self.seq = await store.max_sequence(session, self.cfg.pk, LOCAL)

    async def _write(self, items: list[dict], updates: list[tuple[str, dict]] = ()) -> None:
        """Hele regels (items) en losse kolommen (updates: naam → kolommen) in één keer."""
        if not items and not updates:
            return
        async with self._maker() as session:
            if items:
                await store.put(session, items)
            for name, columns in updates:
                await store.change(session, self.cfg.pk, LOCAL, name, **columns)
            await session.commit()

    def _fail(self, name: str, message: str) -> None:
        if len(self.errors) < MAX_ERRORS or name in self.errors:
            self.errors[name] = message[:300]

    # -- scannen -----------------------------------------------------------------------------

    async def scan(self) -> int:
        """Vergelijkt het platform met de eigen index; geeft het aantal wijzigingen."""
        cfg = self.cfg
        if cfg.node_id is None:
            self.error = "De map in Bestanden is weg"
            return 0
        async with self.lock:
            self.state = "scanning"
            try:
                return await self._scan(cfg.node_id)
            finally:
                self.state = "idle"
                self.last_scan = time.time()

    async def _scan(self, root: uuid.UUID) -> int:
        try:
            items = await self.fs.tree(root)
        except FsError as e:
            # Nooit alles als verwijderd melden omdat de map even niet te vinden is
            self.error = (
                "De map in Bestanden is weg of ligt in de prullenbak"
                if e.kind == "gone"
                else str(e)
            )
            return 0
        self.error = ""
        async with self._maker() as session:
            local = {r.name: r for r in await store.rows(session, self.cfg.pk, [LOCAL])}
        alias = self._aliases(items, local)
        paths: dict[uuid.UUID, str] = {root: ""}
        found: dict[str, Item] = {}
        for it in items:
            if it.id == root:
                continue
            base = paths.get(it.parent_id) if it.parent_id else None
            if base is None:
                continue
            leaf = alias.get(it.id, it.name)
            path = f"{base}/{leaf}" if base else leaf
            paths[it.id] = path
            found[path] = it
        receive_only = self.cfg.type == "receiveonly"
        now = int(time.time())
        pending: list[dict] = []
        updates: list[tuple[str, dict]] = []
        changes = 0

        async def flush(force: bool = False) -> None:
            nonlocal pending, updates
            if (pending or updates) and (force or len(pending) + len(updates) >= COMMIT_EVERY):
                await self._write(pending, updates)
                if pending:
                    self.announce()
                pending, updates = [], []

        for path, it in found.items():
            cur = local.get(path)
            if self.matcher.ignored(path):
                if cur is not None and not cur.deleted and not cur.invalid:
                    updates.append((path, self._invalid()))
                    changes += 1
                    await flush()
                continue
            entry = await self._scanned(path, it, cur, now, receive_only)
            if isinstance(entry, dict):
                pending.append(entry)
                changes += 1
            elif entry is not None:
                updates.append(entry)
            await flush()
        for name, cur in local.items():
            if name in found or cur.deleted:
                continue
            if self.matcher.ignored(name):
                if not cur.invalid:
                    updates.append((name, self._invalid()))
                    changes += 1
                continue
            if cur.is_link and not cur.invalid:
                # A symlink is in the index only: it goes when its folder goes
                parent = name.rpartition("/")[0]
                if not parent or parent in found:
                    continue
            # The time of a deletion is now: with the rule of Syncthing 2 the newest change
            # wins, and a deletion counts as one
            version = proto.updated(cur.version, self.me, now)
            if cur.invalid:
                # It was ignored (or reverted) and is not here. That says nothing about the
                # other devices: with an empty version theirs wins and comes back
                version = {}
            fi = info_of(
                cur, deleted=True, size=0, modified_s=now, version=version,
                modified_by=self.me, sequence=self.next_seq(), invalid=False,
            )  # fmt: skip
            pending.append(store.values(self.cfg.pk, LOCAL, fi, local_changed=receive_only))
            changes += 1
            await flush()
        await flush(force=True)
        self.scanned = True
        if changes:
            log.info("sync %s: %s change(s) scanned", self.cfg.id, changes)
            self.announce()
            self.wake_pull.set()
        return changes

    def _invalid(self) -> dict:
        """Een pad dat nu genegeerd wordt: blijft in de index, maar ongeldig (de anderen halen
        het niet bij ons)."""
        return {"invalid": True, "sequence": self.next_seq()}

    @staticmethod
    def _aliases(items: list[Item], local: dict[str, store.Row]) -> dict[uuid.UUID, str]:
        """Files stores a name without the spaces around it. A device may have " a.txt" or a
        folder "b ": item in Files → that part of the path as the devices know it, so that the
        name stays what it was there. Read from our index: the row of the item itself, or of
        anything below it."""
        odd = [r for r in local.values() if r.node_id is not None and edged(r.name)]
        if not odd:
            return {}
        by_id = {it.id: it for it in items}
        out: dict[uuid.UUID, str] = {}
        for row in odd:
            if row.deleted:
                continue
            node = by_id.get(row.node_id)  # type: ignore[arg-type]
            for part in reversed(row.name.split("/")):
                if node is None or part.strip() != node.name:
                    break  # renamed or moved in Files since: the name of Files counts
                if part != node.name:
                    out.setdefault(node.id, part)
                node = by_id.get(node.parent_id) if node.parent_id else None
        return out

    async def _scanned(
        self, path: str, it: Item, cur: store.Row | None, now: int, receive_only: bool
    ) -> dict | tuple[str, dict] | None:
        """De nieuwe regel voor dit pad, (pad, kolommen) als alleen de koppeling met het
        platform veranderde, of None als er niets veranderde."""
        live = cur is not None and not cur.deleted
        seconds, nanos = to_ns(it.modified)
        if it.is_dir:
            if live and cur.is_dir and not cur.invalid:  # type: ignore[union-attr]
                if cur.node_id != it.id:  # type: ignore[union-attr]
                    return path, {"node_id": it.id}
                return None
            fi = proto.FileInfo(
                name=path, type=proto.DIRECTORY, permissions=0o755, modified_s=seconds,
                modified_ns=nanos, modified_by=self.me, no_permissions=True,
                version=proto.updated(cur.version if cur else {}, self.me, now),
                sequence=self.next_seq(),
            )  # fmt: skip
            return store.values(self.cfg.pk, LOCAL, fi, node_id=it.id, local_changed=receive_only)
        same = (
            live
            and cur.is_file  # type: ignore[union-attr]
            and (cur.blob or EMPTY_SHA) == (it.blob or EMPTY_SHA)  # type: ignore[union-attr]
            and cur.size == it.size  # type: ignore[union-attr]
            and same_time(it.modified, cur.modified_s, cur.modified_ns)  # type: ignore[union-attr]
        )
        if same and not cur.invalid:  # type: ignore[union-attr]
            if cur.node_id != it.id:  # type: ignore[union-attr]
                return path, {"node_id": it.id}
            return None
        if same and cur is not None and cur.invalid:
            # Niet meer genegeerd, en niets veranderd: alleen weer geldig
            return path, {"invalid": False, "sequence": self.next_seq(), "node_id": it.id}
        try:
            packed, bs = await self._blocks(it, cur)
        except OSError as e:
            self._fail(path, f"Inhoud niet te lezen: {e}")
            return None
        before = cur.version if cur else {}
        if cur is not None and cur.invalid and cur.node_id is None:
            # We only knew that it existed elsewhere (it was ignored here): this file is not a
            # newer version of theirs. Without their counters the two are in conflict, and the
            # usual rule decides (like Syncthing)
            before = {k: v for k, v in before.items() if k == self.me}
        fi = proto.FileInfo(
            name=path, type=proto.FILE, size=it.size, permissions=0o644, modified_s=seconds,
            modified_ns=nanos, modified_by=self.me, no_permissions=True,
            version=proto.updated(before, self.me, now),
            sequence=self.next_seq(), block_size=bs,
        )  # fmt: skip
        self.errors.pop(path, None)
        return store.values(
            self.cfg.pk, LOCAL, fi, node_id=it.id, blob=it.blob or EMPTY_SHA, packed=packed,
            local_changed=receive_only,
        )  # fmt: skip

    async def _blocks(self, it: Item, cur: store.Row | None) -> tuple[bytes, int]:
        size = it.size
        bs = proto.block_size(size)
        if cur is not None and cur.block_size and cur.is_file:
            old = cur.block_size
            if (bs > old and bs // old <= 2) or (old > bs and old // bs <= 2):
                bs = old
        if size == 0:
            return store.EMPTY_HASH, bs
        blob = it.blob or EMPTY_SHA
        async with self._maker() as session:
            known = await session.scalar(
                select(SyncFile.blocks)
                .where(
                    SyncFile.device == LOCAL,
                    SyncFile.blob == blob,
                    SyncFile.block_size == bs,
                    SyncFile.deleted.is_(False),
                    SyncFile.size == size,
                )
                .limit(1)
            )
        if known and len(known) == ((size + bs - 1) // bs) * store.HASH_LEN:
            return known, bs
        path = self.fs.blob_path(blob)
        packed = await anyio.to_thread.run_sync(hash_blocks, path, bs, size)
        return packed, bs

    # -- vergelijken ---------------------------------------------------------------------------

    async def analyze(self) -> Plan:
        devices = [d for d in self.cfg.devices if d]
        async with self._maker() as session:
            found = await store.rows(session, self.cfg.pk, [LOCAL, *devices])
        by_name: dict[str, dict[str, store.Row]] = {}
        for row in found:
            by_name.setdefault(row.name, {})[row.device] = row
        plan = Plan()
        s = plan.summary
        need_bytes = dict.fromkeys(devices, 0)
        need_items = dict.fromkeys(devices, 0)
        newest = self.newest
        old = int(time.time()) - FORGET_S
        for name, entries in by_name.items():
            local = entries.get(LOCAL)
            if local is not None:
                plan.local[name] = local
                if local.local_changed:
                    s.local_changes += 1
            glob = global_of(entries, newest)
            if glob is None:
                continue
            if glob.deleted and all(
                r.deleted and 1_000_000_000 < max(r.version.values(), default=0) < old
                for r in entries.values()
            ):
                # Every counter of a version is the time of a change: nobody touched this for
                # a long time, and nobody still has it
                plan.forget.append(name)
            plan.globals[name] = glob
            if glob.deleted:
                s.global_deleted += 1
            elif glob.is_dir:
                s.global_dirs += 1
            else:
                s.global_files += 1
                s.global_bytes += glob.size
            if local is not None and not local.deleted and not local.invalid:
                if local.is_dir:
                    s.local_dirs += 1
                else:
                    s.local_files += 1
                    s.local_bytes += local.size
            for dev in devices:
                row = entries.get(dev)
                if row is not None and row.invalid:
                    continue
                if not have(row, glob):
                    need_items[dev] += 1
                    need_bytes[dev] += 0 if glob.deleted else glob.size
            if have(local, glob):
                continue
            if self.matcher.ignored(name):
                if local is None or local.node_id is None:
                    plan.ignored.append(glob)
                continue
            holders = [
                d for d, r in entries.items()
                if d != LOCAL and r.valid and proto.compare(r.version, glob.version) == proto.EQUAL
            ]  # fmt: skip
            plan.need.append(Need(name, glob, local, holders))
            if glob.deleted:
                s.need_deletes += 1
            else:
                s.need_items += 1
                s.need_bytes += glob.size
        total = s.global_bytes
        for dev in devices:
            if total:
                pct = 100.0 * (total - need_bytes[dev]) / total
            else:
                pct = 100.0 if not need_items[dev] else 95.0
            s.completion[dev] = round(max(0.0, min(100.0, pct)), 1)
            s.remote_need[dev] = need_items[dev]
        self.summary = s
        self._local = plan.local
        self._owners = {
            r.node_id: n for n, r in plan.local.items() if r.node_id is not None and not r.deleted
        }
        self.need_list = [
            {"name": n.name, "size": n.glob.size, "deleted": n.glob.deleted, "dir": n.glob.is_dir}
            for n in plan.need[:100]
        ]
        return plan

    # -- ophalen -------------------------------------------------------------------------------

    async def pull(self) -> int:
        """Eén ronde: analyseren en (als de map ontvangt) ophalen. Geeft hoeveel er nog nodig
        is (0 = bij)."""
        if not self.scanned:
            return 0
        async with self.lock:
            plan = await self.analyze()
            if self.cfg.type != "sendonly" and not self.cfg.paused:
                await self._skip_ignored(plan.ignored)
                await self._forget(plan.forget)
            if self.cfg.type == "sendonly" or self.cfg.paused or not plan.need:
                return len(plan.need)
            self.state = "syncing"
            self._dirs = {}
            try:
                await self._pull(plan)
            finally:
                self.state = "idle"
                self.current = None
                self.last_pull = time.time()
            plan = await self.analyze()
            return len(plan.need)

    async def _pull(self, plan: Plan) -> None:
        dirs = sorted(
            (n for n in plan.need if n.glob.is_dir and not n.glob.deleted),
            key=lambda n: (depth(n.name), n.name),
        )
        files = [n for n in plan.need if n.glob.is_file and not n.glob.deleted]
        other = [
            n for n in plan.need
            if not n.glob.deleted and not (n.glob.is_dir or n.glob.is_file)
        ]  # fmt: skip
        deletes = sorted(
            (n for n in plan.need if n.glob.deleted),
            key=lambda n: (-depth(n.name), n.name),
        )
        order = ORDERS.get(self.cfg.order)
        if order is not None:
            files.sort(key=order)
        else:
            random.shuffle(files)
        rescan = False
        changed = 0
        for item in [*dirs, *files, *other, *deletes]:
            if self.cfg.paused:
                break
            try:
                if item.glob.deleted:
                    done = await self._pull_delete(item)
                elif item.glob.is_dir:
                    done = await self._pull_dir(item)
                elif item.glob.is_file:
                    done = await self._pull_file(item)
                else:
                    done = await self._pull_link(item)
                if done:
                    changed += 1
                    self.errors.pop(item.name, None)
                    if changed % 20 == 0:
                        self.announce()
            except Retry as e:
                rescan = True
                self._fail(item.name, str(e) or "Gewijzigd in het platform; eerst opnieuw scannen")
            except Waiting as e:
                self._fail(item.name, str(e))
            except FsError as e:
                self._fail(item.name, _fs_text(e))
            except (ConnError, TimeoutError) as e:
                self._fail(item.name, f"Ophalen mislukt: {e}")
            except OSError as e:
                self._fail(item.name, f"Schijf: {e}")
        if changed:
            self.announce()
        if rescan:
            self.wake_scan.set()

    async def _skip_ignored(self, globs: list[store.Row]) -> None:
        """What an ignore pattern keeps out of Files but exists on the other devices: in our
        index as their version, marked invalid. Like Syncthing, so that those devices do not
        show this one as behind for ever. When the pattern goes, the scan clears the version
        and the item is fetched after all."""
        by_device: dict[str, list[str]] = {}
        for glob in globs:
            by_device.setdefault(glob.device, []).append(store.key_of(glob.name))
        for device, keys in by_device.items():
            for i in range(0, len(keys), store.BATCH):
                async with self._maker() as session:
                    found = await session.scalars(
                        select(SyncFile).where(
                            SyncFile.folder_id == self.cfg.pk,
                            SyncFile.device == device,
                            SyncFile.key.in_(keys[i : i + store.BATCH]),
                        )
                    )
                    items = []
                    for full in found:
                        fi = store.to_info(full, for_wire=False)
                        fi.blocks = []
                        fi.invalid = True
                        fi.sequence = self.next_seq()
                        items.append(store.values(self.cfg.pk, LOCAL, fi, packed=b""))
                await self._write(items)
        if globs:
            self.announce()

    async def _forget(self, names: list[str]) -> None:
        """Deletions that every device has known about for FORGET_S: out of the index, like
        Syncthing 2. The row with the highest sequence number of each device stays, ours too:
        that number says where the next index update starts, and it must never go back."""
        if not names or time.time() - self._forgot_at < FORGET_EVERY_S:
            return
        self._forgot_at = time.time()
        keys = [store.key_of(n) for n in names]
        gone = 0
        async with self._maker() as session:
            tops = await session.execute(
                select(SyncFile.device, func.max(SyncFile.sequence))
                .where(SyncFile.folder_id == self.cfg.pk)
                .group_by(SyncFile.device)
            )
            keep = [or_(SyncFile.device != dev, SyncFile.sequence != seq) for dev, seq in tops]
            for i in range(0, len(keys), store.BATCH):
                found = await session.execute(
                    delete(SyncFile).where(
                        SyncFile.folder_id == self.cfg.pk,
                        SyncFile.key.in_(keys[i : i + store.BATCH]),
                        SyncFile.deleted.is_(True),
                        *keep,
                    )
                )
                gone += found.rowcount or 0
            await session.commit()
        if gone:
            log.info("sync %s: %s old deletion(s) forgotten", self.cfg.id, gone)

    async def _record(self, glob: store.Row, *, node_id, blob, packed: bytes | None) -> None:
        """Wij hebben nu de globale versie van dit pad."""
        async with self._maker() as session:
            full = await store.full(session, self.cfg.pk, glob.device, glob.name)
        if full is None:
            raise Retry("De versie van het andere apparaat veranderde intussen")
        fi = store.to_info(full, for_wire=False)
        fi.sequence = self.next_seq()
        fi.invalid = False
        await self._write([
            store.values(self.cfg.pk, LOCAL, fi, node_id=node_id, blob=blob,
                         packed=packed if packed is not None else (full.blocks or b""))
        ])  # fmt: skip
        if node_id is not None:
            self._owners[node_id] = glob.name

    def _claim(self, node_id: uuid.UUID, name: str) -> None:
        """This item in Files belongs to this path of the devices. Two paths that differ only
        in spaces around a name cannot share it: the first one keeps it."""
        owner = self._owners.setdefault(node_id, name)
        if owner != name:
            raise FsError("exists", f"Botst met {owner!r} (alleen spaties rond de naam anders)")

    async def _dir_of(self, parts: list[str]) -> uuid.UUID:
        """De map voor deze padstukken (wat ontbreekt, wordt gemaakt)."""
        assert self.cfg.node_id is not None
        current = self.cfg.node_id
        path = ""
        for part in parts:
            path = f"{path}/{part}" if path else part
            known = self._dirs.get(path)
            if known is not None:
                current = known
                continue
            leaf = part.strip()
            child = await self.fs.child(current, leaf)
            if child is None:
                child = await self.fs.mkdir(current, leaf)
            elif not child.is_dir:
                raise FsError("exists", f"{path} is een bestand in het platform")
            elif child.name != leaf:
                raise FsError("exists", f"{path} bestaat als {child.name} (hoofdletters)")
            self._claim(child.id, path)
            self._dirs[path] = child.id
            current = child.id
        return current

    def _check_name(self, name: str) -> list[str]:
        parts = name.split("/")
        for p in parts:
            if not p.strip() or p in (".", "..") or len(p) > 255 or any(c in p for c in "\\\x00"):
                raise FsError("invalid", "Ongeldige naam voor het platform")
        return parts

    async def _existing(self, parent: uuid.UUID, name: str, local: store.Row | None) -> Item | None:
        """Wat er nu in het platform op die plek staat (name: het pad op de apparaten); Retry
        als dat niet klopt met onze index (dan veranderde het na de laatste scan)."""
        leaf = name.rpartition("/")[2].strip()
        existing = await self.fs.child(parent, leaf)
        live = (
            local is not None
            and not local.deleted
            and not local.invalid
            and local.node_id is not None
        )
        if existing is None:
            if live:
                raise Retry("Weg in het platform; eerst opnieuw scannen")
            return None
        if existing.name != leaf:
            raise FsError("exists", f"Botst met {existing.name} (alleen hoofdletters anders)")
        self._claim(existing.id, name)
        if not live:
            raise Retry("Nieuw in het platform; eerst opnieuw scannen")
        assert local is not None
        if existing.id != local.node_id:
            raise Retry("Gewijzigd in het platform; eerst opnieuw scannen")
        if not existing.is_dir and (existing.blob or EMPTY_SHA) != (local.blob or EMPTY_SHA):
            raise Retry("Gewijzigd in het platform; eerst opnieuw scannen")
        return existing

    async def _pull_dir(self, item: Need) -> bool:
        parts = self._check_name(item.name)
        parent = await self._dir_of(parts[:-1])
        existing = await self._existing(parent, item.name, item.local)
        if existing is not None and not existing.is_dir:
            # Was een bestand, wordt een map
            await self.fs.trash(existing.id)
            self._owners.pop(existing.id, None)
            existing = None
        if existing is None:
            existing = await self.fs.mkdir(parent, parts[-1].strip())
        self._dirs[item.name] = existing.id
        await self._record(item.glob, node_id=existing.id, blob=None, packed=b"")
        return True

    async def _pull_delete(self, item: Need) -> bool:
        if self.cfg.ignore_delete:
            return False
        await self._remove(item)
        await self._record(item.glob, node_id=None, blob=None, packed=b"")
        return True

    async def _pull_link(self, item: Need) -> bool:
        """A symlink does not exist in Files. It stays in our index only, so that the other
        devices of the folder still get it from us; what was at that place here goes away as
        with a deletion. Its folder must exist: the scan drops a symlink without one."""
        parts = self._check_name(item.name)
        await self._dir_of(parts[:-1])
        await self._remove(item)
        await self._record(item.glob, node_id=None, blob=None, packed=b"")
        return True

    async def _remove(self, item: Need) -> None:
        """What we have at this path goes to the trash, because the global version is a
        deletion (or a symlink). Retry when Files changed after the last scan."""
        local = item.local
        if local is None or local.deleted or local.node_id is None:
            return
        node = await self.fs.item(local.node_id)
        if node is None:
            return
        if node.is_dir != local.is_dir or (
            not node.is_dir and (node.blob or EMPTY_SHA) != (local.blob or EMPTY_SHA)
        ):
            raise Retry("Gewijzigd in het platform; eerst opnieuw scannen")
        self._owners.pop(node.id, None)
        if node.is_dir:
            if not await self._may_go(item.name, node):
                return
        elif (
            self.cfg.max_conflicts != 0
            and not local.invalid
            and node.parent_id is not None
            and proto.concurrent(proto.compare(item.glob.version, local.version))
        ):
            # A deletion won from a change that was made here at the same time (the rule of
            # Syncthing 2): our file stays, as a conflict copy
            await self.fs.rename(node.id, conflict_name(node.name, local.modified_by))
            await self._trim_conflicts(node.parent_id, node.name)
            return
        await self.fs.trash(node.id)

    async def _may_go(self, name: str, node: Item) -> bool:
        """Can this folder, deleted elsewhere, go to the trash? As in Syncthing: what an ignore
        pattern with (?d) covers, and temporary files, go along with it. Any other ignored item
        keeps the folder (FsError), and so does anything that we still have in the index. What
        the index does not know yet is scanned first (Retry). False: in a receive-only folder
        the only thing left was added here; the folder stays as a local change."""
        items = await self.fs.tree(node.id)
        paths = {node.id: name}
        ignored = known = added = False
        for it in items:
            if it.id == node.id:
                continue
            base = paths.get(it.parent_id) if it.parent_id else None
            if base is None:
                continue
            path = paths[it.id] = self._owners.get(it.id) or f"{base}/{it.name}"
            if self.matcher.deletable(path):
                continue
            if self.matcher.ignored(path):
                ignored = True
                continue
            row = self._local.get(path)
            if row is None or row.deleted or row.node_id != it.id:
                raise Retry("Nieuw in het platform; eerst opnieuw scannen")
            if row.local_changed:
                added = True
            else:
                known = True
        if ignored:
            raise FsError(
                "not_empty",
                "Map is elders verwijderd, maar bevat hier genegeerde bestanden; zet (?d) voor "
                "het patroon om ze mee te verwijderen",
            )
        if known:
            raise FsError("not_empty", "Map is elders verwijderd maar is hier niet leeg")
        return not added

    async def _pull_file(self, item: Need) -> bool:
        glob, local = item.glob, item.local
        parts = self._check_name(item.name)
        parent = await self._dir_of(parts[:-1])
        leaf = parts[-1].strip()
        existing = await self._existing(parent, item.name, local)
        mtime = from_ns(glob.modified_s, glob.modified_ns)
        if existing is not None and existing.is_dir:
            if await self.fs.has_children(existing.id):
                raise FsError("not_empty", "Hier staat een map met inhoud")
            await self.fs.trash(existing.id)
            self._owners.pop(existing.id, None)
            existing = None
        if (
            existing is not None
            and local is not None
            and local.is_file
            and local.blocks_hash
            and local.blocks_hash == glob.blocks_hash
            and local.size == glob.size
        ):
            # Dezelfde inhoud: alleen de versie en de tijd overnemen
            if not same_time(existing.modified, glob.modified_s, glob.modified_ns):
                await self.fs.set_mtime(existing.id, mtime)
            await self._record(glob, node_id=existing.id, blob=existing.blob or EMPTY_SHA,
                               packed=None)  # fmt: skip
            return True
        async with self._maker() as session:
            full = await store.full(session, self.cfg.pk, glob.device, glob.name)
            mine = (
                await store.full(session, self.cfg.pk, LOCAL, glob.name)
                if existing is not None
                else None
            )
        if full is None or full.deleted or full.type != proto.FILE:
            raise Retry("De versie van het andere apparaat veranderde intussen")
        if (
            existing is not None
            and local is not None
            and proto.concurrent(proto.compare(glob.version, local.version))
            and self.cfg.max_conflicts != 0
        ):
            await self._conflict_copy(parent, leaf, existing, local)
        tmp, sha, kept = await self._fetch(full, mine, parent, item.holders)
        placed = await self.fs.put(
            parent, leaf, tmp, sha, full.size, mtime, only=existing.id if existing else None,
            keep=kept,
        )  # fmt: skip
        await self._record(glob, node_id=placed.id, blob=sha, packed=full.blocks or b"")
        return True

    async def _conflict_copy(
        self, parent: uuid.UUID, leaf: str, existing: Item, local: store.Row
    ) -> None:
        name = conflict_name(leaf, local.modified_by)
        if existing.blob and existing.size:
            tmp = await self.fs.link_blob(existing.blob)
        else:
            tmp = self.fs.new_temp()
        await self.fs.put(
            parent, name, tmp, existing.blob or EMPTY_SHA, existing.size, existing.modified, None
        )
        await self._trim_conflicts(parent, leaf)

    async def _trim_conflicts(self, parent: uuid.UUID, leaf: str) -> None:
        """Hooguit max_conflicts conflictkopieën van dit bestand; de oudste gaan weg."""
        limit = self.cfg.max_conflicts
        if limit < 0:
            return
        dot = leaf.rfind(".")
        stem, ext = (leaf[:dot], leaf[dot:]) if dot >= 0 else (leaf, "")
        prefix = f"{stem}.sync-conflict-"
        copies = sorted(
            (c for c in await self.fs.children(parent)
             if not c.is_dir and c.name.startswith(prefix) and c.name.endswith(ext)),
            key=lambda c: c.name,
        )  # fmt: skip
        for old in copies[: max(0, len(copies) - limit)]:
            await self.fs.trash(old.id)

    async def _reusable(self, full: SyncFile) -> str | None:
        """A file with exactly these blocks that is in the platform already (moved, copied, or
        the same photo in another folder), as its blob. Only from this folder, or from another
        synced folder of the same user that every device of this folder takes part in as well:
        reusing content must never hand a device something through this folder that it could
        not get before."""
        mine = set(self.cfg.devices)
        async with self._maker() as session:
            found = await session.execute(
                select(SyncFile.blob, SyncFile.folder_id, SyncFolder.devices)
                .join(SyncFolder, SyncFolder.id == SyncFile.folder_id)
                .where(
                    SyncFolder.user_id == self.cfg.user_id,
                    SyncFile.device == LOCAL,
                    SyncFile.blocks_hash == full.blocks_hash,
                    SyncFile.size == full.size,
                    SyncFile.deleted.is_(False),
                    SyncFile.blob.is_not(None),
                )
                .limit(50)
            )
            for blob, folder_pk, devices in found:
                if folder_pk == self.cfg.pk or mine <= set(devices or []):
                    return blob
        return None

    async def _check_room(self, parent: uuid.UUID, size: int, on_disk: int) -> None:
        """Is there room for this file before we start fetching it? size counts for the quota
        (the old content stays as a version), on_disk is what still has to be written."""
        quota, disk = await self.fs.room(parent)
        if on_disk > disk:
            raise FsError("no_room", "Te weinig vrije ruimte op de schijf van het platform")
        if quota is not None and size > quota:
            raise FsError("no_room")

    async def _fetch(
        self, full: SyncFile, mine: SyncFile | None, parent: uuid.UUID, holders: list[str]
    ) -> tuple[Path, str, bool]:
        """De inhoud in een tijdelijk bestand; geeft (pad, sha256, of het een download is die
        hervat kan worden). What arrived stays when the connection breaks: the next attempt goes
        on from the last block that is whole (app/sync/fs.py Fs.partial)."""
        size = full.size
        if size == 0:
            return self.fs.new_temp(), EMPTY_SHA, False
        same = await self._reusable(full)
        if same and await anyio.Path(self.fs.blob_path(same)).exists():
            try:
                return await self.fs.link_blob(same), same, False
            except OSError as e:  # our own copy is unreadable or damaged: ask the other device
                log.warning("sync: local copy of %s not usable: %s", full.name, e)
        bs = full.block_size or proto.MIN_BLOCK
        hashes = store.hashes_of(full.blocks or b"")
        if len(hashes) != (size + bs - 1) // bs:
            raise FsError("invalid", "Onvolledige bloklijst")
        have_local: dict[bytes, int] = {}
        local_path: Path | None = None
        if mine is not None and mine.blob and mine.block_size == bs and not mine.deleted:
            local_path = self.fs.blob_path(mine.blob)
            for i, h in enumerate(store.hashes_of(mine.blocks or b"")):
                have_local.setdefault(h, i)
        tmp = self.fs.partial(f"{self.cfg.pk.hex}-{store.key_of(full.name)}")
        digest = hashlib.sha256()
        first = await anyio.to_thread.run_sync(resume, tmp, hashes, bs, digest)
        done = min(size, first * bs)
        if first < len(hashes):
            await self._check_room(parent, size, size - done)
        devices = [d for d in holders if self.engine.connection(d) is not None]
        if not devices and any(h not in have_local for h in hashes[first:]):
            raise Waiting("Geen verbonden apparaat met deze versie")
        self.current = {"name": full.name, "done": done, "total": size}
        # Hooguit ±64 MiB onderweg (blokken zijn 128 KiB tot 16 MiB)
        window = max(2, min(WINDOW, (64 * 1024 * 1024) // bs))
        sem = asyncio.Semaphore(window)

        async def get(i: int, h: bytes) -> bytes:
            offset = i * bs
            n = min(bs, size - offset)
            async with sem:
                if h in have_local and local_path is not None:
                    j = have_local[h]
                    data = await anyio.to_thread.run_sync(read_at, local_path, j * bs, n)
                    if hashlib.sha256(data).digest() == h:
                        return data
                tried: list[str] = []
                for attempt in range(max(1, len(devices)) * 2):
                    choices = [d for d in devices if d not in tried] or devices
                    if not choices:
                        break
                    dev = choices[(i + attempt) % len(choices)]
                    conn = self.engine.connection(dev)
                    if conn is None:
                        tried.append(dev)
                        continue
                    try:
                        data = await self.engine.request(conn, self, full.name, offset, n, h, i)
                    except ConnError:
                        tried.append(dev)
                        continue
                    if len(data) == n and hashlib.sha256(data).digest() == h:
                        return data
                    tried.append(dev)
                raise ConnError(f"blok {i} niet goed ontvangen")

        progress = self.current
        async with await anyio.open_file(tmp, "ab") as out:
            tasks: list[asyncio.Task[bytes]] = []
            try:
                for i in range(first, len(hashes)):
                    tasks.append(asyncio.create_task(get(i, hashes[i])))
                    if len(tasks) > window:
                        data = await tasks.pop(0)
                        await out.write(data)
                        digest.update(data)
                        progress["done"] += len(data)
                while tasks:
                    data = await tasks.pop(0)
                    await out.write(data)
                    digest.update(data)
                    progress["done"] += len(data)
            finally:
                for t in tasks:
                    t.cancel()
        return tmp, digest.hexdigest(), True

    # -- knoppen ------------------------------------------------------------------------------

    async def override(self) -> int:
        """Alleen verzenden: onze versie wint overal (Syncthing "Override Changes")."""
        async with self.lock:
            plan = await self.analyze()
            now = int(time.time())
            out = []
            async with self._maker() as session:
                for item in plan.need:
                    local = item.local
                    if local is None:
                        fi = info_of(
                            item.glob, deleted=True, size=0, sequence=self.next_seq(),
                            version=proto.updated(item.glob.version, self.me, now),
                            modified_s=now, modified_by=self.me, invalid=False,
                        )  # fmt: skip
                        out.append(store.values(self.cfg.pk, LOCAL, fi, packed=b""))
                        continue
                    full = await store.full(session, self.cfg.pk, LOCAL, local.name)
                    if full is None:
                        continue
                    fi = store.to_info(full, for_wire=False)
                    fi.version = proto.updated(proto.merged(local.version, item.glob.version),
                                               self.me, now)  # fmt: skip
                    fi.modified_by = self.me
                    fi.sequence = self.next_seq()
                    out.append(store.values(self.cfg.pk, LOCAL, fi, node_id=full.node_id,
                                            blob=full.blob, packed=full.blocks or b""))  # fmt: skip
            await self._write(out)
        if out:
            self.announce()
        return len(out)

    async def revert(self) -> int:
        """Alleen ontvangen: eigen wijzigingen terugdraaien (Syncthing "Revert Local
        Changes"). Wat er bij kwam, gaat naar de prullenbak; wat gewijzigd of weg was, komt terug
        bij de volgende ophaling (de huidige inhoud blijft als versie)."""
        count = 0
        async with self.lock:
            plan = await self.analyze()
            updates: list[tuple[str, dict]] = []
            gone: list[str] = []
            changed = sorted(
                (r for r in plan.local.values() if r.local_changed),
                key=lambda r: (-depth(r.name), r.name),
            )
            for local in changed:
                glob = plan.globals.get(local.name)
                count += 1
                if glob is None or glob.deleted:
                    if local.node_id and not local.deleted:
                        node = await self.fs.item(local.node_id)
                        if node is not None and not (
                            node.is_dir and await self.fs.has_children(node.id)
                        ):
                            await self.fs.trash(node.id)
                    gone.append(local.name)
                    continue
                # Een lege versie: de globale wint en wordt opgehaald
                updates.append((local.name, {
                    "version": {}, "invalid": True, "local_changed": False,
                    "sequence": self.next_seq(),
                }))  # fmt: skip
            async with self._maker() as session:
                for name in gone:
                    full = await store.full(session, self.cfg.pk, LOCAL, name)
                    if full is not None:
                        await session.delete(full)
                await session.commit()
            await self._write([], updates)
        self.announce()
        self.wake_pull.set()
        return count

    def public(self) -> dict:
        return {
            "state": "paused" if self.cfg.paused else ("error" if self.error else self.state),
            "error": self.error,
            "errors": [{"name": k, "error": v} for k, v in list(self.errors.items())[:100]],
            "error_count": len(self.errors),
            "summary": self.summary.public(),
            "need": self.need_list,
            "last_scan": self.last_scan,
            "last_pull": self.last_pull,
            "current": self.current,
            "refused": {d: why for d, why in self.refused.items() if d in self.cfg.devices},
            "scanned": self.scanned,
        }


def _fs_text(e: FsError) -> str:
    texts = {
        "no_room": "Geen ruimte meer (quotum)",
        "invalid": "Ongeldige naam voor het platform",
        "gone": "Weg in het platform",
        "denied": "Geen toegang",
    }
    return str(e) if str(e) and str(e) != e.kind else texts.get(e.kind, e.kind)
