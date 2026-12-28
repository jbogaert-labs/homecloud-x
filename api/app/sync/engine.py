"""De motor van Synchroniseren (plugin `sync`, docs/synchroniseren.md): het platform als één
Syncthing-apparaat.

- Luistert op TCP 22000 (instelbaar) en belt zelf apparaten met een vast adres, of een adres uit
  de lokale ontdekking (UDP 21027).
- Per verbinding: ClusterConfig (welke mappen we delen en hoe ver we van elkaar zijn), dan de
  index (alles, of alleen wat na het laatste volgnummer kwam), dan verzoeken om blokken heen en
  weer.
- Per gedeelde map een lus: scannen (elke rescan_s seconden, en meteen na een wijziging op deze
  node), vergelijken en ophalen (app/sync/folder.py).
- Wat de web-app toont (verbindingen, wachtende apparaten en mappen, de stand per map) schrijft
  hij elke paar seconden in setting "sync:status". Vragen van de web-app (nu scannen,
  overschrijven, terugdraaien) staan in sync_folder.requested; de configuratie leest hij elke
  CHECK_S seconden opnieuw.

In het cluster draait de motor op één node (singleton "sync"); de andere nodes sturen
verbindingen op de poort door naar die node (forward).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import logging
import secrets
import socket
import struct
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import anyio.to_thread
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import events, netguard, plugins
from app.config import Settings
from app.db import get_engine
from app.models import Node, Setting, SyncDevice, SyncFolder, User
from app.sync import crypt, ident, manage, proto, store
from app.sync.conn import Connection, ConnError, establish, follows_newest
from app.sync.folder import Config, Folder, read_at
from app.sync.limit import Limit

log = logging.getLogger("platform.sync")

PLUGIN = "sync"
DEFAULT_PORT = 22000
DISCOVERY_PORT = 21027
CHECK_S = 3.0
DIAL_S = 60.0
STATUS_S = 3.0
ANNOUNCE_S = 30.0
DISCOVERED_S = 120.0
INDEX_BATCH = 1000
INDEX_BYTES = 2 * 1024 * 1024
REQUESTS_PER_CONN = 16
PENDING_KEEP_S = 7 * 24 * 3600

STATUS_KEY = "sync:status"
IGNORED_KEY = "sync:ignored"
# Which program each device runs (device ID → {name, version, newest}); kept so that the
# conflict rule of a folder is known while a device is away (Engine.newest_wins)
CLIENTS_KEY = "sync:clients"


def _kib(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _lowest(a: int, b: int) -> int:
    """De strengste van twee limieten (0 = geen)."""
    return min(a, b) if a and b else a or b


def options(state: dict) -> dict[str, Any]:
    raw = plugins.options_of(state, PLUGIN)
    try:
        port = int(raw.get("port") or DEFAULT_PORT)
    except (TypeError, ValueError):
        port = DEFAULT_PORT
    if not 1 <= port <= 65535:
        port = DEFAULT_PORT
    addresses = [a.strip() for a in str(raw.get("addresses") or "").split(",") if a.strip()]
    return {
        "port": port,
        "name": str(raw.get("device_name") or "").strip() or "HomeCloud-X",
        "addresses": addresses,
        "local_discovery": raw.get("local_discovery", True) not in (False, "false", "0", 0),
        "send_kib": _kib(raw.get("send_kib")),
        "recv_kib": _kib(raw.get("recv_kib")),
    }


def auto_addresses(settings: Settings, state: dict, seen: str | None = None) -> str:
    """Het adres voor je apparaten als de beheerder er geen invulde (Jonas 8-12: de poort en
    het VIP voorinvullen): tcp://<VIP>:<poort> volgens plugins.lan_host, "" als dat onbekend
    is. De motor zelf kondigt dan tcp://:<poort> aan (lokale ontdekking: het adres van wie
    stuurt); dit adres is voor wat gebruikers op hun apparaat invullen."""
    host = plugins.lan_host(settings, state, seen)
    return plugins.tcp_address(host, options(state)["port"]) if host else ""


def parse_address(address: str, default_port: int = DEFAULT_PORT) -> tuple[str, int] | None:
    """tcp://host:poort (ook tcp4/tcp6, [ipv6]:poort, of zonder poort)."""
    a = address.strip()
    for prefix in ("tcp://", "tcp4://", "tcp6://"):
        if a.startswith(prefix):
            a = a[len(prefix) :]
            break
    else:
        if "://" in a:
            return None
    a = a.split("/", 1)[0]
    if not a:
        return None
    if a.startswith("["):
        host, _, rest = a[1:].partition("]")
        port = rest[1:] if rest.startswith(":") else ""
    elif a.count(":") == 1:
        host, port = a.split(":")
    else:
        host, port = a, ""
    try:
        p = int(port) if port else default_port
    except ValueError:
        return None
    if not host or not 1 <= p <= 65535:
        return None
    return host, p


@dataclass
class DeviceCfg:
    id: str
    raw: bytes
    name: str
    addresses: list[str]
    paused: bool
    users: set[uuid.UUID] = field(default_factory=set)
    auto_accept: set[uuid.UUID] = field(default_factory=set)
    # Adressen die een beheerder invulde: die mogen in het eigen netwerk liggen (app.netguard)
    lan: set[str] = field(default_factory=set)
    send_kib: int = 0
    recv_kib: int = 0


async def _open(address: tuple[str, int], allow_lan: bool):
    """Verbinden met een ingevuld adres; zonder allow_lan alleen met het gecontroleerde publieke
    adres (app.netguard)."""
    host, port = address
    if allow_lan:
        return await asyncio.open_connection(host, port)
    last: OSError | None = None
    for ip in await netguard.addresses(host, port):
        try:
            return await asyncio.open_connection(ip, port)
        except OSError as e:
            last = e
    raise last or OSError("geen adres")


def _config(row: SyncFolder, settings: Settings) -> Config:
    return Config(
        pk=row.id, user_id=row.user_id, id=row.folder_id, label=row.label, node_id=row.node_id,
        type=row.type, devices=list(row.devices or []), paused=row.paused,
        rescan_s=row.rescan_s, ignore_delete=row.ignore_delete, ignore=row.ignore or "",
        max_conflicts=row.max_conflicts, order=row.order or "random",
        index_id=store.u64(row.index_id), requested=row.requested,
        passwords=manage.passwords_of(settings, row),
    )  # fmt: skip


def new_index_id() -> int:
    return store.i64(secrets.randbits(63) | 1)


def _seal_infos(infos: list[proto.FileInfo], key: bytes) -> list[proto.FileInfo]:
    return [crypt.seal_info(fi, key) for fi in infos]


def _open_infos(infos: list[proto.FileInfo], key: bytes) -> list[proto.FileInfo]:
    """Wat niet te ontsleutelen is (iets dat daar los bij gezet werd), slaan we over."""
    out = []
    for fi in infos:
        try:
            out.append(crypt.open_info(fi, key))
        except crypt.CryptError:
            log.warning("sync: an encrypted row cannot be read")
    return out


class Engine:
    def __init__(self, settings: Settings, identity: ident.Identity) -> None:
        self.settings = settings
        self.identity = identity
        self.me = identity.short
        self._maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
        self.opts: dict[str, Any] = options({})
        self.devices: dict[str, DeviceCfg] = {}
        self.folders: dict[str, Folder] = {}
        self.folder_tasks: dict[str, asyncio.Task] = {}
        self.conns: dict[str, Connection] = {}
        self.conn_tasks: dict[Connection, dict[str, asyncio.Task]] = {}
        self.sent_shares: dict[str, tuple] = {}
        self.pending_devices: dict[str, dict] = {}
        self.pending_folders: dict[str, dict[str, dict]] = {}
        self.discovered: dict[str, tuple[list[str], float]] = {}
        self.dial_errors: dict[str, str] = {}
        self.ignored: dict[str, Any] = {}
        self.clients: dict[str, dict[str, Any]] | None = None
        self.listen_error = ""
        self.started = time.time()
        self._dirty_nodes: set[uuid.UUID] = set()
        self._rates: dict[str, tuple[float, int, int, float, float]] = {}
        self._server: asyncio.base_events.Server | None = None
        self._port = 0
        self._identity_mtime = 0.0
        # Losse taken (dial, gevraagde mappen): asyncio houdt alleen een zwakke verwijzing bij,
        # zonder deze set kan de GC een lopende taak opruimen
        self.send_limit = Limit()
        self.recv_limit = Limit()
        # Per apparaat: (versturen, ontvangen); blijft als het opnieuw verbindt
        self.limits: dict[str, tuple[Limit, Limit]] = {}
        self._background: set[asyncio.Task] = set()
        self._dialing: set[str] = set()

    # -- algemeen ----------------------------------------------------------------------------

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)
        return task

    @property
    def name(self) -> str:
        return self.opts["name"]

    def connection(self, device_id: str) -> Connection | None:
        conn = self.conns.get(device_id)
        if conn is None or conn.closed.is_set():
            return None
        return conn

    def newest_wins(self, cfg: Config) -> bool:
        """Which rule settles a conflict in this folder. Syncthing 2 lets the newest change
        win, also when that is a deletion; Syncthing 1 lets a change always win from a
        deletion. Devices that do not agree never get the same result, so we follow the
        devices of the folder: the rule of Syncthing 2 only when each of them is known to use
        it. A device that only stores the folder encrypted does not decide anything."""
        clients = self.clients or {}
        return all(
            (clients.get(dev) or {}).get("newest")
            for dev in cfg.devices
            if dev not in cfg.passwords
        )

    async def _client_seen(self, dev_id: str, hello: proto.Hello) -> None:
        entry = {
            "name": hello.client_name[:40],
            "version": hello.client_version[:40],
            "newest": follows_newest(hello.client_name, hello.client_version),
        }
        if self.clients is None:
            self.clients = {}
        if self.clients.get(dev_id) == entry:
            return
        self.clients[dev_id] = entry
        with contextlib.suppress(Exception):
            async with self._maker() as session:
                known = {d: c for d, c in self.clients.items() if d in self.devices}
                await write_setting(session, CLIENTS_KEY, known)
                await session.commit()

    def _tap(self, type: str, data: dict[str, Any]) -> None:
        if not type.startswith("node."):
            return
        for key in ("parent_id", "old_parent_id", "id"):
            value = data.get(key)
            if value:
                with contextlib.suppress(ValueError):
                    self._dirty_nodes.add(uuid.UUID(str(value)))

    async def run(self) -> None:
        events.taps.append(self._tap)
        loops = [
            asyncio.create_task(self._config_loop(), name="sync config"),
            asyncio.create_task(self._dial_loop(), name="sync bellen"),
            asyncio.create_task(self._status_loop(), name="sync status"),
            asyncio.create_task(self._dirty_loop(), name="sync wijzigingen"),
            asyncio.create_task(self._discovery(), name="sync ontdekking"),
        ]
        try:
            done, _ = await asyncio.wait(loops, return_when=asyncio.FIRST_EXCEPTION)
            for t in done:
                t.result()
        finally:
            with contextlib.suppress(ValueError):
                events.taps.remove(self._tap)
            for t in loops:
                t.cancel()
            await self.stop()

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
        for conn in list(self.conns.values()):
            await conn.close("platform stopt")
        for t in self.folder_tasks.values():
            t.cancel()
        tasks = list(self.folder_tasks.values()) + list(self._background)
        for t in self._background:
            t.cancel()
        self.folder_tasks.clear()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    # -- configuratie ---------------------------------------------------------------------------

    async def _config_loop(self) -> None:
        while True:
            try:
                await self.reload()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - bv. de database even weg
                log.exception("sync: configuration not read")
            await asyncio.sleep(CHECK_S)

    async def reload(self) -> None:
        async with self._maker() as session:
            state = await plugins.read(session)
            device_rows = list(await session.scalars(select(SyncDevice)))
            folder_rows = list(await session.scalars(select(SyncFolder)))
            admins = set(await session.scalars(select(User.id).where(User.role == "admin")))
            ignored = await session.get(Setting, IGNORED_KEY, populate_existing=True)
            if self.clients is None:
                clients = await session.get(Setting, CLIENTS_KEY)
                self.clients = dict(clients.value or {}) if clients is not None else {}
            requested = [r for r in folder_rows if r.requested]
            if requested:
                await session.execute(
                    update(SyncFolder)
                    .where(SyncFolder.id.in_([r.id for r in requested]))
                    .values(requested=None)
                )
                await session.commit()
        self.ignored = dict(ignored.value) if ignored is not None else {}
        self.opts = options(state)
        self.send_limit.rate = self.opts["send_kib"]
        self.recv_limit.rate = self.opts["recv_kib"]
        await self._identity_check()
        await self._listen()

        devices: dict[str, DeviceCfg] = {}
        for row in device_rows:
            try:
                raw = ident.parse_id(row.device_id)
            except ident.BadDeviceId:
                continue
            dev_id = ident.format_id(raw)
            if dev_id == self.identity.device_id:
                continue
            dev = devices.get(dev_id)
            if dev is None:
                dev = devices[dev_id] = DeviceCfg(
                    dev_id, raw, row.name or dev_id[:7], list(row.addresses or []), row.paused
                )
            else:
                dev.addresses = sorted(set(dev.addresses) | set(row.addresses or []))
                dev.paused = dev.paused and row.paused
            dev.send_kib = _lowest(dev.send_kib, row.send_kib)
            dev.recv_kib = _lowest(dev.recv_kib, row.recv_kib)
            dev.users.add(row.user_id)
            if row.user_id in admins:
                dev.lan |= set(row.addresses or [])
            if row.auto_accept:
                dev.auto_accept.add(row.user_id)
        self.devices = devices
        for dev_id in set(self.limits) - set(devices):
            del self.limits[dev_id]
        for dev_id, dev in devices.items():
            send, recv = self.limits.setdefault(dev_id, (Limit(), Limit()))
            send.rate, recv.rate = dev.send_kib, dev.recv_kib
        for dev_id in list(self.pending_devices):
            if dev_id in devices:
                del self.pending_devices[dev_id]

        wanted: dict[str, Config] = {}
        for row in folder_rows:
            cfg = _config(row, self.settings)
            # Alleen apparaten die de eigenaar zelf kent
            cfg.devices = [
                d for d in cfg.devices if d in devices and row.user_id in devices[d].users
            ]
            wanted[cfg.id] = cfg
        for folder_id in list(self.folders):
            cfg = wanted.get(folder_id)
            if cfg is None or not cfg.same_setup(self.folders[folder_id].cfg):
                await self._stop_folder(folder_id)
        for folder_id, cfg in wanted.items():
            folder = self.folders.get(folder_id)
            if folder is None:
                folder = Folder(self, cfg)
                self.folders[folder_id] = folder
                self.folder_tasks[folder_id] = asyncio.create_task(
                    self._folder_loop(folder), name=f"sync map {folder_id}"
                )
                await self._prune(cfg)
            else:
                before = set(folder.cfg.devices)
                for dev_id in list(folder.refused):
                    if folder.cfg.passwords.get(dev_id) != cfg.passwords.get(dev_id):
                        del folder.refused[dev_id]  # opnieuw bekijken bij het verbinden
                folder.configure(cfg)
                if set(cfg.devices) != before:
                    await self._prune(cfg)
                    folder.wake_pull.set()
            if cfg.requested:
                self._spawn(self._requested(folder, cfg.requested))

        for dev_id, conn in list(self.conns.items()):
            dev = devices.get(dev_id)
            if dev is None or dev.paused:
                await conn.close("niet meer gekoppeld" if dev is None else "gepauzeerd")
                continue
            if self._password_changed(conn):
                # Wat er al afgesproken was, geldt niet meer: opnieuw beginnen
                await conn.close("wachtwoord van een map gewijzigd")
                continue
            shares = self._shares(dev_id)
            if shares != self.sent_shares.get(dev_id):
                with contextlib.suppress(ConnError):
                    await self._send_config(conn)

    async def _identity_check(self) -> None:
        path = ident._dir(self.settings) / "cert.pem"
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return
        if not self._identity_mtime:
            self._identity_mtime = mtime
            return
        if mtime != self._identity_mtime:
            self._identity_mtime = mtime
            identity = await anyio.to_thread.run_sync(ident.load, self.settings)
            if identity.raw != self.identity.raw:
                log.info("sync: new device ID %s", identity.device_id)
                self.identity = identity
                self.me = identity.short
                for conn in list(self.conns.values()):
                    await conn.close("nieuw apparaat-ID")
                if self._server is not None:
                    self._server.close()
                    self._server = None
                    self._port = 0

    async def _listen(self) -> None:
        port = self.opts["port"]
        if self._server is not None and port == self._port:
            return
        if self._server is not None:
            self._server.close()
            self._server = None
        try:
            self._server = await asyncio.start_server(self._inbound, port=port, reuse_address=True)
            self._port = port
            self.listen_error = ""
            log.info("sync: listening on port %s (device %s)", port, self.identity.device_id)
        except OSError as e:
            self.listen_error = f"Poort {port}: {e.strerror or e}"
            self._port = 0

    def _shares(self, dev_id: str) -> tuple:
        return tuple(
            sorted(
                (f.cfg.id, f.cfg.label, f.cfg.paused, f.cfg.type)
                for f in self.folders.values()
                if dev_id in f.cfg.devices
            )
        )

    def _password_changed(self, conn: Connection) -> bool:
        """Kondigden we een map aan met een ander wachtwoord (of zonder) dan nu?"""
        return any(
            f.cfg.id in conn.announced
            and conn.announced[f.cfg.id] != f.cfg.passwords.get(conn.peer_id)
            for f in self.folders.values()
        )

    async def _key(self, folder_id: str, password: str) -> bytes:
        return await anyio.to_thread.run_sync(crypt.folder_key, folder_id, password)

    @staticmethod
    def _agreed(conn: Connection, folder: Folder) -> bool:
        """Mag er iets van deze map over deze verbinding? Alleen als wat we aankondigden (wel of
        niet versleuteld) nog klopt, en de andere kant het zo aannam."""
        return (
            conn.peer_id in folder.cfg.devices
            and not folder.cfg.paused
            and conn.peer_id not in folder.refused
            and folder.cfg.id in conn.announced
            and conn.announced[folder.cfg.id] == folder.cfg.passwords.get(conn.peer_id)
        )

    async def _prune(self, cfg: Config) -> None:
        """Wat apparaten die niet meer meedoen van deze map wisten, mag weg."""
        from app.models import SyncFile, SyncRemote

        async with self._maker() as session:
            keep = [store.LOCAL, *cfg.devices]
            found = await session.scalars(
                select(SyncFile.device)
                .where(SyncFile.folder_id == cfg.pk, SyncFile.device.not_in(keep))
                .distinct()
            )
            for device in list(found):
                await store.drop(session, cfg.pk, device)
            remotes = await session.scalars(
                select(SyncRemote).where(SyncRemote.folder_id == cfg.pk)
            )
            for r in remotes:
                if r.device not in keep:
                    await session.delete(r)
            await session.commit()

    async def _stop_folder(self, folder_id: str) -> None:
        self.folders.pop(folder_id, None)
        task = self.folder_tasks.pop(folder_id, None)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        for tasks in self.conn_tasks.values():
            t = tasks.pop(folder_id, None)
            if t is not None:
                t.cancel()

    async def _requested(self, folder: Folder, what: str) -> None:
        try:
            if what == "scan":
                folder.wake_scan.set()
            elif what == "override" and folder.cfg.type == "sendonly":
                await folder.override()
            elif what == "revert" and folder.cfg.type == "receiveonly":
                await folder.revert()
            elif what == "reset":
                folder.errors.clear()
                folder.wake_scan.set()
        except Exception:  # noqa: BLE001
            log.exception("sync %s: %s failed", folder.cfg.id, what)

    # -- per map ------------------------------------------------------------------------------

    async def _folder_loop(self, folder: Folder) -> None:
        await folder.init()
        next_scan = 0.0
        retry_at: float | None = None
        while True:
            try:
                if folder.cfg.paused:
                    folder.state = "paused"
                    await asyncio.sleep(2)
                    continue
                now = time.monotonic()
                if folder.wake_scan.is_set() or now >= next_scan:
                    if folder.wake_scan.is_set() and folder.scanned:
                        await asyncio.sleep(1.0)  # meer wijzigingen ineens
                    folder.wake_scan.clear()
                    await folder.scan()
                    next_scan = time.monotonic() + max(10, folder.cfg.rescan_s or 3600)
                    folder.wake_pull.set()
                if folder.wake_pull.is_set() or (retry_at and time.monotonic() >= retry_at):
                    await asyncio.sleep(0.5)
                    folder.wake_pull.clear()
                    retry_at = None
                    left = await folder.pull()
                    if left and folder.cfg.type != "sendonly":
                        retry_at = time.monotonic() + 60
                wait = next_scan - time.monotonic()
                if retry_at is not None:
                    wait = min(wait, retry_at - time.monotonic())
                await _wait_any([folder.wake_scan, folder.wake_pull], max(0.1, wait))
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - de volgende ronde opnieuw
                log.exception("sync %s: round failed", folder.cfg.id)
                folder.error = f"{type(e).__name__}: {e}"[:300]
                await asyncio.sleep(10)

    async def _dirty_loop(self) -> None:
        """Een wijziging op deze node: scan de mappen waaronder ze viel (na ±1 s)."""
        while True:
            await asyncio.sleep(1.0)
            if not self._dirty_nodes or not self.folders:
                self._dirty_nodes.clear()
                continue
            start = list(self._dirty_nodes)
            self._dirty_nodes.clear()
            roots = {f.cfg.node_id: f for f in self.folders.values() if f.cfg.node_id}
            try:
                async with self._maker() as session:
                    found: set[uuid.UUID] = set()
                    for i in range(0, len(start), 500):
                        chunk = start[i : i + 500]
                        base = (
                            select(Node.id, Node.parent_id)
                            .where(Node.id.in_(chunk))
                            .cte("up", recursive=True)
                        )
                        up = base.union(
                            select(Node.id, Node.parent_id).where(Node.id == base.c.parent_id)
                        )
                        found.update(r[0] for r in await session.execute(select(up.c.id)))
            except Exception:  # noqa: BLE001
                log.warning("sync: changes not checked", exc_info=True)
                continue
            for node_id in found & set(roots):
                folder = roots[node_id]
                if folder.state != "syncing":
                    folder.wake_scan.set()

    # -- verbindingen ---------------------------------------------------------------------------

    async def _inbound(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername") or ("?", 0)
        host = f"[{peer[0]}]" if ":" in str(peer[0]) else str(peer[0])
        address = f"tcp://{host}:{peer[1]}"
        try:
            conn = await establish(reader, writer, self.identity, self.name, True, address)
        except ConnError as e:
            log.debug("sync: incoming connection from %s: %s", address, e)
            return
        await self._connected(conn)

    async def _dial_loop(self) -> None:
        await asyncio.sleep(2)
        while True:
            for dev in list(self.devices.values()):
                if dev.paused or dev.id in self._dialing or self.connection(dev.id) is not None:
                    continue
                addresses = self._addresses(dev)
                if addresses:
                    self._spawn(self._dial(dev, addresses))
            await asyncio.sleep(DIAL_S)

    def _addresses(self, dev: DeviceCfg) -> list[str]:
        out = [a for a in dev.addresses if a != "dynamic"]
        if "dynamic" in dev.addresses or not dev.addresses:
            found = self.discovered.get(dev.id)
            if found and time.time() - found[1] < DISCOVERED_S:
                out.extend(a for a in found[0] if a not in out)
        return out

    async def _dial(self, dev: DeviceCfg, addresses: list[str]) -> None:
        # Eén poging per toestel tegelijk: met veel adressen (10 s per adres) duurt een poging
        # langer dan DIAL_S, en dan startte de volgende ronde een tweede ernaast
        self._dialing.add(dev.id)
        try:
            await self._dial_addresses(dev, addresses)
        finally:
            self._dialing.discard(dev.id)

    async def _dial_addresses(self, dev: DeviceCfg, addresses: list[str]) -> None:
        errors = []
        # Wat een apparaat op het eigen netwerk zelf aankondigt, mag ook
        near = set((self.discovered.get(dev.id) or ([], 0))[0])
        for address in addresses:
            if self.connection(dev.id) is not None:
                return
            target = parse_address(address)
            if target is None:
                errors.append(f"{address}: ongeldig adres")
                continue
            try:
                reader, writer = await asyncio.wait_for(
                    _open(target, address in dev.lan or address in near), 10
                )
            except netguard.Refused as e:
                errors.append(f"{address}: {e}")
                continue
            except (OSError, TimeoutError) as e:
                errors.append(f"{address}: {getattr(e, 'strerror', None) or type(e).__name__}")
                continue
            try:
                conn = await establish(reader, writer, self.identity, self.name, False, address)
            except ConnError as e:
                errors.append(f"{address}: {e}")
                continue
            if conn.peer_id != dev.id:
                await conn.close("verkeerd apparaat")
                errors.append(f"{address}: een ander apparaat ({conn.peer_id[:7]})")
                continue
            self.dial_errors.pop(dev.id, None)
            await self._connected(conn)
            return
        if errors:
            self.dial_errors[dev.id] = "; ".join(errors)[:500]

    async def _connected(self, conn: Connection) -> None:
        dev = self.devices.get(conn.peer_id)
        if dev is None:
            if conn.peer_id not in (self.ignored.get("devices") or {}):
                self.pending_devices[conn.peer_id] = {
                    "name": conn.hello.device_name,
                    "address": conn.address,
                    "client": f"{conn.hello.client_name} {conn.hello.client_version}".strip(),
                    "time": time.time(),
                }
            await conn.close("onbekend apparaat")
            return
        if dev.paused:
            await conn.close("gepauzeerd")
            return
        if self.connection(dev.id) is not None:
            await conn.close("al verbonden")
            return
        self.conns[dev.id] = conn
        self.conn_tasks[conn] = {}
        send, recv = self.limits.setdefault(dev.id, (Limit(), Limit()))
        conn.send_limits, conn.recv_limits = (self.send_limit, send), (self.recv_limit, recv)
        log.info("sync: connected to %s (%s, %s)", dev.name, conn.peer_id[:7], conn.address)
        await self._seen(dev.id, conn.address)
        await self._client_seen(dev.id, conn.hello)
        try:
            await self._send_config(conn)
            await conn.run(self._handle)
        except ConnError:
            pass
        finally:
            await conn.close(conn.close_reason or "klaar")
            if self.conns.get(dev.id) is conn:
                del self.conns[dev.id]
            for t in self.conn_tasks.pop(conn, {}).values():
                t.cancel()
            log.info("sync: connection to %s closed: %s", dev.name, conn.close_reason)
            await self._seen(dev.id, conn.address)
            for folder in self.folders.values():
                if dev.id in folder.cfg.devices:
                    folder.wake_pull.set()

    async def _seen(self, dev_id: str, address: str) -> None:
        with contextlib.suppress(Exception):
            async with self._maker() as session:
                await session.execute(
                    update(SyncDevice)
                    .where(SyncDevice.device_id == dev_id)
                    .values(last_seen=datetime.now(UTC), last_address=address[:300])
                )
                await session.commit()

    async def _send_config(self, conn: Connection) -> None:
        dev = self.devices.get(conn.peer_id)
        if dev is None:
            return
        cc = proto.ClusterConfig()
        async with self._maker() as session:
            for folder in self.folders.values():
                cfg = folder.cfg
                if conn.peer_id not in cfg.devices:
                    continue
                password = cfg.passwords.get(conn.peer_id)
                if password == "":
                    folder.refused[conn.peer_id] = "password_lost"
                    continue
                token = b""
                if password is not None:
                    key = conn.keys[cfg.id] = await self._key(cfg.id, password)
                    token = crypt.token(cfg.id, key)
                conn.announced[cfg.id] = password
                remote_index = await store.remote_index(session, cfg.pk, conn.peer_id)
                remote_max = await store.max_sequence(session, cfg.pk, conn.peer_id)
                devices = [
                    proto.Device(
                        id=self.identity.raw, name=self.name,
                        addresses=list(self.opts["addresses"]) or ["dynamic"],
                        max_sequence=folder.seq, index_id=cfg.index_id,
                    ),
                    proto.Device(
                        id=conn.peer, name=dev.name, addresses=dev.addresses or ["dynamic"],
                        max_sequence=remote_max, index_id=remote_index,
                        encryption_password_token=token,
                    ),
                ]  # fmt: skip
                cc.folders.append(
                    proto.Folder(
                        id=cfg.id,
                        label=cfg.label,
                        type=proto.SEND_ONLY if cfg.type == "sendonly" else proto.SEND_RECEIVE,
                        paused=cfg.paused,
                        devices=devices,
                    )
                )
        self.sent_shares[conn.peer_id] = self._shares(conn.peer_id)
        await conn.send(proto.CLUSTER_CONFIG, cc.encode())

    async def _handle(self, conn: Connection, kind: int, body: bytes) -> None:
        if kind == proto.CLUSTER_CONFIG:
            await self._on_config(conn, proto.ClusterConfig.decode(body))
        elif kind in (proto.INDEX, proto.INDEX_UPDATE):
            await self._on_index(conn, proto.Index.decode(body), kind == proto.INDEX)
        elif kind == proto.REQUEST:
            request = proto.Request.decode(body)
            sem = getattr(conn, "_requests", None)
            if sem is None:
                sem = asyncio.Semaphore(REQUESTS_PER_CONN)
                conn._requests = sem  # type: ignore[attr-defined]
            await sem.acquire()
            task = asyncio.create_task(self._on_request(conn, request))
            task.add_done_callback(lambda _t: sem.release())

    @staticmethod
    def _refusal(
        password: bool, key: bytes | None, folder_id: str,
        mine: proto.Device | None, theirs: proto.Device | None,
    ) -> str | None:  # fmt: skip
        """Waarom deze map niet over deze verbinding kan, of None. Een versleutelde map mag nooit
        als gewone map beginnen, en andersom (zoals ccCheckEncryption van Syncthing)."""
        ours = mine.encryption_password_token if mine is not None else b""
        other = theirs.encryption_password_token if theirs is not None else b""
        if not password:
            if ours:
                return "receive_encrypted"  # de andere kant wil dat wij versleuteld bewaren
            return "needs_password" if other else None
        if bool(ours) == bool(other):
            return "plain"
        same = key is not None and hmac.compare_digest(ours or other, crypt.token(folder_id, key))
        return None if same else "password"

    async def _on_config(self, conn: Connection, cc: proto.ClusterConfig) -> None:
        conn.remote_config = cc
        dev = self.devices.get(conn.peer_id)
        if dev is None:
            return
        offered: dict[str, dict] = {}
        ignored_folders = (self.ignored.get("folders") or {}).get(conn.peer_id) or {}
        tasks = self.conn_tasks.setdefault(conn, {})
        for rf in cc.folders:
            folder = self.folders.get(rf.id)
            if folder is None or conn.peer_id not in folder.cfg.devices:
                if rf.id not in ignored_folders:
                    offered[rf.id] = {"label": rf.label, "time": time.time()}
                    me = next((d for d in rf.devices if d.id == self.identity.raw), None)
                    if me is not None and me.encryption_password_token:
                        offered[rf.id]["encrypted"] = True
                continue
            old = tasks.pop(rf.id, None)
            if old is not None:
                old.cancel()
            if folder.cfg.paused or rf.paused:
                continue
            mine = next((d for d in rf.devices if d.id == self.identity.raw), None)
            theirs = next((d for d in rf.devices if d.id == conn.peer), None)
            refusal = self._refusal(
                conn.peer_id in folder.cfg.passwords, conn.keys.get(rf.id), rf.id, mine, theirs
            )
            if refusal is not None:
                if folder.refused.get(conn.peer_id) != refusal:
                    log.warning("sync: folder %s not with %s: %s", rf.id, dev.name, refusal)
                folder.refused[conn.peer_id] = refusal
                continue
            folder.refused.pop(conn.peer_id, None)
            start = 0
            if mine is not None and store.u64(mine.index_id) == folder.cfg.index_id:
                start = mine.max_sequence if 0 <= mine.max_sequence <= folder.seq else 0
            async with self._maker() as session:
                known = await store.remote_index(session, folder.cfg.pk, conn.peer_id)
                their_index = store.u64(theirs.index_id) if theirs is not None else 0
                if their_index == 0 or their_index != known:
                    await store.drop(session, folder.cfg.pk, conn.peer_id)
                    await store.set_remote_index(session, folder.cfg.pk, conn.peer_id, their_index)
                    await session.commit()
            tasks[rf.id] = asyncio.create_task(self._sender(conn, folder, start))
            folder.wake_pull.set()
        previous = self.pending_folders.get(conn.peer_id, {})
        for folder_id, info in offered.items():
            if folder_id in previous:
                info["time"] = previous[folder_id]["time"]
        self.pending_folders[conn.peer_id] = offered
        if offered and dev.auto_accept:
            await self._auto_accept(dev, offered)

    async def _auto_accept(self, dev: DeviceCfg, offered: dict[str, dict]) -> None:
        for folder_id, info in offered.items():
            if folder_id in self.folders or info.get("encrypted"):
                continue
            user_id = sorted(dev.auto_accept)[0]
            try:
                await manage.accept_folder(
                    self.settings, user_id, dev.id, folder_id, info.get("label") or folder_id
                )
                log.info("sync: folder %s from %s accepted automatically", folder_id, dev.name)
            except Exception:  # noqa: BLE001
                log.warning("sync: folder %s not accepted", folder_id, exc_info=True)

    async def _on_index(self, conn: Connection, index: proto.Index, full: bool) -> None:
        folder = self.folders.get(index.folder)
        if folder is None or not self._agreed(conn, folder):
            return
        found = index.files
        key = conn.keys.get(index.folder)
        if key is not None:
            found = await anyio.to_thread.run_sync(_open_infos, found, key)
        items = []
        for fi in found:
            if not fi.name or len(fi.name.encode("utf-8", "surrogateescape")) > 8192:
                continue
            if not store.blocks_regular(fi):
                fi.invalid = True
                fi.blocks = []
            items.append(store.values(folder.cfg.pk, conn.peer_id, fi))
        async with self._maker() as session:
            if full:
                await store.drop(session, folder.cfg.pk, conn.peer_id)
            await store.put(session, items)
            await session.commit()
        folder.wake_pull.set()

    async def _on_request(self, conn: Connection, req: proto.Request) -> None:
        code, data = proto.NO_ERROR, b""
        folder = self.folders.get(req.folder)
        key = conn.keys.get(req.folder)
        padded = False
        if key is not None:
            try:
                req = crypt.open_request(req, key)
            except crypt.CryptError:
                folder = None
            # Een klein laatste blok vraagt de andere kant aangevuld tot MIN_SIZE
            padded = req.size == crypt.MIN_SIZE
        if (
            folder is None
            or not self._agreed(conn, folder)
            or req.from_temporary
            or req.offset < 0
            or not 0 <= req.size <= proto.MAX_BLOCK
        ):
            code = proto.GENERIC if folder is None else proto.NO_SUCH_FILE
        else:
            async with self._maker() as session:
                row = await store.full(session, folder.cfg.pk, store.LOCAL, req.name)
            if (
                row is None
                or row.deleted
                or row.invalid
                or row.local_changed
                or row.type != proto.FILE
                or not row.blob
            ):
                code = proto.NO_SUCH_FILE
            elif req.offset + (0 if padded else req.size) > row.size:
                code = proto.INVALID_FILE
            else:
                try:
                    data = await anyio.to_thread.run_sync(
                        read_at, folder.fs.blob_path(row.blob), req.offset, req.size
                    )
                except OSError:
                    code, data = proto.NO_SUCH_FILE, b""
                    folder.wake_scan.set()
                else:
                    wanted = min(req.size, row.size - req.offset)
                    if len(data) != wanted or (
                        req.hash and hashlib.sha256(data).digest() != req.hash
                    ):
                        code, data = proto.NO_SUCH_FILE, b""
                        folder.wake_scan.set()
                    elif key is not None:
                        data = await anyio.to_thread.run_sync(crypt.seal_block, data, req.name, key)
        with contextlib.suppress(ConnError):
            await conn.send(proto.RESPONSE, proto.Response(req.id, data, code).encode())

    async def request(
        self, conn: Connection, folder: Folder, name: str, offset: int, size: int, hash: bytes,
        block_no: int,
    ) -> bytes:  # fmt: skip
        """Een blok van het andere apparaat, ontsleuteld als het daar versleuteld staat."""
        if not self._agreed(conn, folder):
            raise ConnError("de map is niet afgesproken")
        key = conn.keys.get(folder.cfg.id)
        if key is None:
            return await conn.request(folder.cfg.id, name, offset, size, hash, block_no)
        r = crypt.seal_request(
            proto.Request(0, folder.cfg.id, name, offset, size, hash, block_no=block_no), key
        )
        data = await conn.request(r.folder, r.name, r.offset, r.size, r.hash, r.block_no)
        try:
            return await anyio.to_thread.run_sync(crypt.open_block, data, name, key, size)
        except crypt.CryptError as e:
            raise ConnError(str(e)) from None

    async def _sender(self, conn: Connection, folder: Folder, start: int) -> None:
        """Onze index naar de andere kant: eerst wat hij nog niet heeft, daarna elke wijziging."""
        seq, first = start, start == 0
        key = conn.keys.get(folder.cfg.id)
        try:
            while not conn.closed.is_set():
                if not self._agreed(conn, folder):
                    return
                changed = folder.changed
                async with self._maker() as session:
                    batch = await store.since(session, folder.cfg.pk, store.LOCAL, seq, INDEX_BATCH)
                if batch:
                    infos, size = [], 0
                    for row in batch:
                        fi = store.to_info(row)
                        infos.append(fi)
                        size += len(row.blocks or b"") + len(row.name) + 64
                        seq = row.sequence
                        if size >= INDEX_BYTES:
                            break
                    if key is not None:
                        infos = await anyio.to_thread.run_sync(_seal_infos, infos, key)
                    msg = proto.Index(folder.cfg.id, infos).encode()
                    await conn.send(proto.INDEX if first else proto.INDEX_UPDATE, msg)
                    first = False
                    conn.sent_seq[folder.cfg.id] = seq
                    continue
                if first:
                    await conn.send(proto.INDEX, proto.Index(folder.cfg.id, []).encode())
                    first = False
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(changed.wait(), 60)
        except ConnError:
            return

    # -- ontdekking (UDP 21027) ----------------------------------------------------------------

    async def _discovery(self) -> None:
        """Lokale ontdekking zoals Syncthing: elke 30 s een aankondiging (broadcast) en luisteren
        naar die van anderen. Werkt alleen als de container het LAN ziet (host-netwerk)."""
        loop = asyncio.get_running_loop()
        instance = store.i64(secrets.randbits(63))
        sock: socket.socket | None = None
        while True:
            if not self.opts["local_discovery"]:
                if sock is not None:
                    loop.remove_reader(sock.fileno())
                    sock.close()
                    sock = None
                await asyncio.sleep(10)
                continue
            if sock is None:
                try:
                    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    with contextlib.suppress(OSError, AttributeError):
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                    sock.bind(("", DISCOVERY_PORT))
                    sock.setblocking(False)
                    loop.add_reader(sock.fileno(), self._received, sock)
                except OSError as e:
                    log.info("sync: local discovery not available: %s", e)
                    if sock is not None:
                        sock.close()
                    sock = None
                    await asyncio.sleep(300)
                    continue
            port = self._port or self.opts["port"]
            addresses = list(self.opts["addresses"]) or [f"tcp://:{port}"]
            body = proto.Announce(self.identity.raw, addresses, instance).encode()
            packet = struct.pack(">I", proto.LOCAL_MAGIC) + body
            with contextlib.suppress(OSError):
                sock.sendto(packet, ("255.255.255.255", DISCOVERY_PORT))
            try:
                await asyncio.sleep(ANNOUNCE_S)
            except asyncio.CancelledError:
                loop.remove_reader(sock.fileno())
                sock.close()
                raise

    def _received(self, sock: socket.socket) -> None:
        try:
            data, (host, _port) = sock.recvfrom(65536)
        except OSError:
            return
        if len(data) < 4 or struct.unpack(">I", data[:4])[0] != proto.LOCAL_MAGIC:
            return
        try:
            ann = proto.Announce.decode(data[4:])
            dev_id = ident.format_id(ann.id)
        except (proto.ProtoError, ValueError):
            return
        if dev_id == self.identity.device_id:
            return
        found = []
        for address in ann.addresses[:16]:
            target = parse_address(address)
            if target is None:
                continue
            h, p = target
            if h in ("", "0.0.0.0", "::"):
                h = host
            found.append(f"tcp://{f'[{h}]' if ':' in h else h}:{p}")
        if not found:
            found = [f"tcp://{host}:{DEFAULT_PORT}"]
        self.discovered[dev_id] = (found, time.time())

    # -- stand voor de web-app -----------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        now = time.time()
        conns = {}
        for dev_id, conn in self.conns.items():
            if conn.closed.is_set():
                continue
            prev = self._rates.get(dev_id)
            rate_in = rate_out = 0.0
            if prev is not None and now > prev[0]:
                dt = now - prev[0]
                rate_in = max(0.0, (conn.bytes_in - prev[1]) / dt)
                rate_out = max(0.0, (conn.bytes_out - prev[2]) / dt)
            self._rates[dev_id] = (now, conn.bytes_in, conn.bytes_out, rate_in, rate_out)
            conns[dev_id] = {
                "address": conn.address,
                "inbound": conn.inbound,
                "device_name": conn.hello.device_name,
                "client": f"{conn.hello.client_name} {conn.hello.client_version}".strip(),
                "since": conn.started,
                "in": conn.bytes_in,
                "out": conn.bytes_out,
                "rate_in": round(rate_in),
                "rate_out": round(rate_out),
            }
        for dev_id in list(self.pending_devices):
            if now - self.pending_devices[dev_id]["time"] > PENDING_KEEP_S:
                del self.pending_devices[dev_id]
        return {
            "node": self.settings.node_name,
            "at": now,
            "started": self.started,
            "device_id": self.identity.device_id,
            "name": self.name,
            "port": self._port,
            "listen_error": self.listen_error,
            "addresses": self.opts["addresses"],
            "connections": conns,
            "folders": {fid: f.public() for fid, f in self.folders.items()},
            "pending_devices": self.pending_devices,
            "pending_folders": self.pending_folders,
            "discovered": {
                d: v[0] for d, v in self.discovered.items() if now - v[1] < DISCOVERED_S
            },
            "dial_errors": self.dial_errors,
        }

    async def _status_loop(self) -> None:
        while True:
            try:
                value = self.status()
                async with self._maker() as session:
                    await write_setting(session, STATUS_KEY, value)
                    await session.commit()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.warning("sync: state not written", exc_info=True)
            await asyncio.sleep(STATUS_S)


async def write_setting(session: AsyncSession, key: str, value: dict) -> None:
    row = await session.get(Setting, key)
    if row is None:
        session.add(Setting(key=key, value=value))
    else:
        row.value = value


async def _wait_any(evs: list[asyncio.Event], seconds: float) -> None:
    waiters = [asyncio.create_task(e.wait()) for e in evs]
    try:
        await asyncio.wait(waiters, timeout=seconds, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for w in waiters:
            w.cancel()


# -- de taak van de plugin ------------------------------------------------------------------------


@contextlib.asynccontextmanager
async def _engine_lock(settings: Settings) -> AsyncIterator[asyncio.Event | None]:
    """Het slot voor de motor, zolang hij draait. None: een andere node heeft hem. Anders een
    Event dat gezet wordt als het slot weg is (de databaseverbinding viel weg; dan kan een andere
    node hem nemen, en mag deze motor niet doorlopen: twee motoren met één apparaat-ID)."""
    from app import singleton

    engine = get_engine(settings)
    if engine.dialect.name != "postgresql":
        yield asyncio.Event()
        return
    key = singleton.key_of("sync-motor")
    async with engine.connect() as conn:
        got = bool(await conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": key}))
        await conn.commit()
        if not got:
            yield None
            return
        lost = asyncio.Event()

        async def watch() -> None:
            while True:
                await asyncio.sleep(15)
                try:
                    await asyncio.wait_for(conn.scalar(text("SELECT 1")), 10)
                    await conn.commit()
                except Exception:  # noqa: BLE001
                    lost.set()
                    return

        watcher = asyncio.create_task(watch())
        try:
            yield lost
        finally:
            watcher.cancel()
            with contextlib.suppress(Exception):
                await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})
                await conn.commit()


async def serve(settings: Settings) -> None:
    """De taak van de plugin: de motor op de node die het slot krijgt; de andere nodes sturen
    verbindingen op de poort door naar die node."""
    while True:
        async with _engine_lock(settings) as lost:
            if lost is not None:
                identity = await anyio.to_thread.run_sync(ident.load, settings)
                engine = Engine(settings, identity)
                async with AsyncSession(get_engine(settings)) as session:
                    await write_setting(session, "sync:engine", {"node": settings.node_name})
                    await session.commit()
                run = asyncio.create_task(engine.run(), name="sync motor")
                gone = asyncio.create_task(lost.wait())
                try:
                    done, _ = await asyncio.wait({run, gone}, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for t in (run, gone):
                        t.cancel()
                    await asyncio.gather(run, gone, return_exceptions=True)
                if run in done:
                    run.result()  # een fout gaat naar de plugin (die start opnieuw)
                else:
                    log.warning("sync: engine lock lost; stopping")
                continue
        await forward(settings, 30.0)


async def forward(settings: Settings, seconds: float) -> None:
    """Zolang een andere node de motor heeft: verbindingen op de poort doorsturen naar die node
    (versleuteld blijft het van begin tot eind; deze node leest niets)."""
    async with AsyncSession(get_engine(settings)) as session:
        state = await plugins.read(session)
        row = await session.get(Setting, "sync:engine")
    holder = (row.value or {}).get("node") if row is not None else None
    ip = dict(settings.nodes()).get(holder or "")
    port = options(state)["port"]
    if not ip or holder == settings.node_name:
        await asyncio.sleep(seconds)
        return

    async def pipe(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        try:
            while data := await r.read(256 * 1024):
                w.write(data)
                await w.drain()
        except (OSError, ConnectionError):
            pass
        finally:
            w.close()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            r2, w2 = await asyncio.wait_for(asyncio.open_connection(ip, port), 10)
        except (OSError, TimeoutError):
            writer.close()
            return
        await asyncio.gather(pipe(reader, w2), pipe(r2, writer))

    try:
        server = await asyncio.start_server(handle, port=port, reuse_address=True)
    except OSError:
        await asyncio.sleep(seconds)
        return
    try:
        await asyncio.sleep(seconds)
    finally:
        server.close()
