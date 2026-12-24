"""De HTTP-kant van de DLNA-server en de taak van de plugin (docs bij app/dlna/__init__.py).

Een kleine HTTP/1.1-server (keep-alive, geen chunked uploads, kop ≤ 16 KB, body ≤ 64 KB):

    GET  /desc.xml              de beschrijving van het toestel
    GET  /cds.xml /cms.xml /mrr.xml   de diensten (SCPD)
    POST /ctl/cds|cms|mrr       SOAP-acties
    SUBSCRIBE/UNSUBSCRIBE /evt/…  een SID terug, en één begin-event (geen latere events)
    GET|HEAD /m/<node>.<ext>    het bestand, met Range
    GET|HEAD /sub/<node>.srt    de externe ondertitel van die video
    GET|HEAD /art/<i|s|a>/<id>  de poster of hoes

Elk verzoek van buiten de toegestane netwerken krijgt 403 en verder niets.
"""

from __future__ import annotations

import asyncio
import contextlib
import email.utils
import ipaddress
import logging
import socket
import time
import uuid
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

import anyio.to_thread
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import __version__, plugins
from app.config import Settings
from app.db import get_engine
from app.dlna import didl
from app.dlna.content import File, NotFound, Tree
from app.dlna.ssdp import Ssdp
from app.models import User

log = logging.getLogger("app.dlna")

PLUGIN = "dlna"
CHECK_S = 5.0
IDLE_S = 60.0
MAX_HEAD = 16 * 1024
FILE_TTL_S = 60.0
USER_TTL_S = 60.0
SOURCE_MIMES = (
    "video/mp4",
    "video/x-matroska",
    "video/x-msvideo",
    "video/mpeg",
    "video/mp2t",
    "video/quicktime",
    "video/webm",
    "video/x-ms-wmv",
    "audio/mpeg",
    "audio/mp4",
    "audio/x-flac",
    "audio/ogg",
    "audio/x-wav",
    "audio/aac",
    "image/jpeg",
    "image/png",
    "text/srt",
)
FEATURE_LIST = (
    '<Features xmlns="urn:schemas-upnp-org:av:avs" '
    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
    'xsi:schemaLocation="urn:schemas-upnp-org:av:avs http://www.upnp.org/schemas/av/avs.xsd">'
    '<Feature name="samsung.com_BASICVIEW" version="1">'
    '<container id="0" type="object.item.audioItem"/>'
    '<container id="0" type="object.item.videoItem"/>'
    "</Feature></Features>"
)


@dataclass(frozen=True)
class Conf:
    port: int = 8200
    name: str = "HomeCloud-X"
    account: str = ""
    address: str = ""
    networks: tuple[str, ...] = ()
    node: str = ""


def conf_of(state: dict) -> Conf:
    o = plugins.options_of(state, PLUGIN)
    try:
        port = int(o.get("port") or 8200)
    except (TypeError, ValueError):
        port = 8200
    if not 1 <= port <= 65535 or port == 1900:
        port = 8200
    address = _ipv4(str(o.get("address") or ""))
    nets = []
    for part in str(o.get("networks") or "").replace(";", ",").split(","):
        with contextlib.suppress(ValueError):
            nets.append(str(ipaddress.ip_network(part.strip(), strict=False)))
    return Conf(
        port=port,
        name=str(o.get("name") or "").strip()[:64] or "HomeCloud-X",
        account=str(o.get("account") or "").strip().lower(),
        address=address,
        networks=tuple(nets),
        node=str(o.get("node") or "").strip(),
    )


def guess_ip() -> str:
    """Het IPv4-adres van de uitgaande route (er gaat geen pakket weg)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def _ipv4(text: str) -> str:
    """Het adres als het een IPv4-adres is (SSDP kondigt een IP aan, geen naam), anders ""."""
    try:
        return str(ipaddress.IPv4Address(text.strip()))
    except ValueError:
        return ""


def allowed_by(networks: tuple[str, ...]):
    extra = [ipaddress.ip_network(n) for n in networks]

    def check(peer: str) -> bool:
        try:
            ip = ipaddress.ip_address(peer.split("%", 1)[0])
        except ValueError:
            return False
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        if ip.is_loopback or ip.is_private or ip.is_link_local:
            return True
        return any(ip.version == n.version and ip in n for n in extra)

    return check


def parse_range(header: str, size: int) -> tuple[int, int] | None:
    """(begin, eind incl.) uit `bytes=a-b`, `bytes=a-` of `bytes=-n`; None = ongeldig. Alleen
    het eerste bereik (tv's vragen er nooit meer)."""
    unit, _, spec = header.partition("=")
    if unit.strip().lower() != "bytes" or size <= 0:
        return None
    first = spec.split(",", 1)[0].strip()
    a, sep, b = first.partition("-")
    if not sep:
        return None
    try:
        if a == "":
            n = int(b)
            if n <= 0:
                return None
            return max(0, size - n), size - 1
        start = int(a)
        end = int(b) if b else size - 1
    except ValueError:
        return None
    if start < 0 or start >= size or end < start:
        return None
    return start, min(end, size - 1)


@dataclass
class Request:
    method: str
    path: str
    headers: dict[str, str]
    body: bytes
    peer: str


class Server:
    def __init__(self, settings: Settings, conf: Conf, host: str) -> None:
        self.settings, self.conf, self.host = settings, conf, host
        self.udn = "uuid:" + str(
            uuid.uuid5(uuid.NAMESPACE_URL, f"platform-dlna/{settings.node_name}")
        )
        self.base = f"http://{host}:{conf.port}"
        self.allowed = allowed_by(conf.networks)
        self.maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
        self.lang = "en" if settings.default_locale == "en" else "nl"
        self.sessions: set[asyncio.Task] = set()
        self._files: dict[tuple[str, str], tuple[float, File]] = {}
        self._user: tuple[float, uuid.UUID | None] = (0.0, None)

    # -- wie ----------------------------------------------------------------------------

    async def _user_of(self, session) -> User | None:
        at, user_id = self._user
        if user_id is not None and time.monotonic() - at < USER_TTL_S:
            return await session.get(User, user_id)
        if self.conf.account:
            user = await session.scalar(select(User).where(User.email == self.conf.account))
        else:
            user = await session.scalar(
                select(User).where(User.role == "admin").order_by(User.created_at).limit(1)
            )
        self._user = (time.monotonic(), user.id if user is not None else None)
        return user

    # -- HTTP ---------------------------------------------------------------------------

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self.sessions.add(task)
        peer = (writer.get_extra_info("peername") or ("?",))[0]
        try:
            if not self.allowed(peer):
                writer.write(
                    b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                )
                return
            while True:
                req = await self._read(reader, peer)
                if req is None:
                    return
                keep = await self._dispatch(req, writer)
                await writer.drain()
                if not keep or req.headers.get("connection", "").lower() == "close":
                    return
        except (ConnectionError, asyncio.IncompleteReadError, TimeoutError):
            return
        except Exception:
            log.exception("dlna: request from %s failed", peer)
        finally:
            with contextlib.suppress(Exception):
                writer.close()
            if task is not None:
                self.sessions.discard(task)

    async def _read(self, reader: asyncio.StreamReader, peer: str) -> Request | None:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), IDLE_S)
        except (asyncio.LimitOverrunError, asyncio.IncompleteReadError, TimeoutError):
            return None
        if len(head) > MAX_HEAD:
            return None
        lines = head.decode("latin-1").split("\r\n")
        parts = lines[0].split(" ")
        if len(parts) != 3:
            return None
        headers: dict[str, str] = {}
        for line in lines[1:]:
            name, sep, value = line.partition(":")
            if sep:
                headers[name.strip().lower()] = value.strip()
        try:
            length = int(headers.get("content-length") or 0)
        except ValueError:
            return None
        if length < 0 or length > didl.MAX_SOAP:
            return None
        body = await reader.readexactly(length) if length else b""
        return Request(parts[0].upper(), unquote(urlsplit(parts[1]).path), headers, body, peer)

    def _head(self, status: str, headers: list[tuple[str, str]]) -> bytes:
        base = [
            ("Server", didl.SERVER),
            ("Date", email.utils.formatdate(usegmt=True)),
            ("Connection", "keep-alive"),
        ]
        lines = [f"HTTP/1.1 {status}", *(f"{k}: {v}" for k, v in base + headers)]
        return ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8")

    def _send(
        self,
        writer,
        status: str,
        body: bytes = b"",
        kind: str = 'text/xml; charset="utf-8"',
        extra: list[tuple[str, str]] | None = None,
        head_only: bool = False,
    ) -> None:
        headers = [("Content-Type", kind), ("Content-Length", str(len(body))), *(extra or [])]
        writer.write(self._head(status, headers) + (b"" if head_only else body))

    async def _dispatch(self, req: Request, writer: asyncio.StreamWriter) -> bool:
        path, method = req.path, req.method
        if method == "GET" and path in ("/", "/desc.xml"):
            body = didl.device_xml(
                udn=self.udn, name=self.conf.name, base=self.base, version=__version__
            )
            self._send(writer, "200 OK", body.encode())
            return True
        if method == "GET" and path.endswith(".xml") and path.count("/") == 1:
            found = didl.scpd(path[1:-4])
            if found is not None:
                self._send(writer, "200 OK", found.encode())
                return True
        if method == "POST" and path.startswith("/ctl/"):
            await self._soap(req, writer, path[5:])
            return True
        if method in ("SUBSCRIBE", "UNSUBSCRIBE") and path.startswith("/evt/"):
            self._subscribe(req, writer, path[5:])
            return True
        if method in ("GET", "HEAD"):
            kind, _, rest = path.lstrip("/").partition("/")
            if kind in ("m", "sub", "art") and rest:
                return await self._file(req, writer, kind, rest)
        self._send(writer, "404 Not Found", b"", "text/plain")
        return True

    # -- SOAP ---------------------------------------------------------------------------

    async def _soap(self, req: Request, writer, key: str) -> None:
        if key not in didl.SERVICES:
            self._send(writer, "404 Not Found", b"", "text/plain")
            return
        service = didl.SERVICES[key][0]
        try:
            action, args = didl.parse_soap(req.body)
            values = await self._action(key, action, args)
            body = didl.soap_reply(service, action, values)
            self._send(writer, "200 OK", body.encode(), extra=[("EXT", "")])
        except didl.SoapError as e:
            self._send(
                writer, "500 Internal Server Error", didl.soap_fault(e.code, e.text).encode()
            )

    async def _action(self, key: str, action: str, args: dict[str, str]):
        if key == "mrr":
            if action in ("IsAuthorized", "IsValidated", "RegisterDevice"):
                return [("Result", 1)] if action != "RegisterDevice" else []
            raise didl.SoapError(401, "Invalid Action")
        if key == "cms":
            if action == "GetProtocolInfo":
                source = ",".join(f"http-get:*:{m}:*" for m in SOURCE_MIMES)
                return [("Source", source), ("Sink", "")]
            if action == "GetCurrentConnectionIDs":
                return [("ConnectionIDs", "0")]
            if action == "GetCurrentConnectionInfo":
                return [
                    ("RcsID", -1),
                    ("AVTransportID", -1),
                    ("ProtocolInfo", ""),
                    ("PeerConnectionManager", ""),
                    ("PeerConnectionID", -1),
                    ("Direction", "Output"),
                    ("Status", "OK"),
                ]
            raise didl.SoapError(401, "Invalid Action")
        if action == "GetSearchCapabilities":
            return [("SearchCaps", "")]
        if action == "GetSortCapabilities":
            return [("SortCaps", "")]
        if action == "X_GetFeatureList":
            return [("FeatureList", FEATURE_LIST)]
        if action == "GetSystemUpdateID":
            async with self.maker() as session:
                tree = await self._tree(session)
                return [("Id", await tree.update_id() if tree else 0)]
        if action == "Browse":
            return await self._browse(args)
        raise didl.SoapError(401, "Invalid Action")

    async def _tree(self, session) -> Tree | None:
        user = await self._user_of(session)
        return None if user is None else Tree(session, self.settings, user, self.base, self.lang)

    async def _browse(self, args: dict[str, str]):
        oid = args.get("ObjectID", "0") or "0"
        flag = args.get("BrowseFlag", "")
        try:
            start = int(args.get("StartingIndex") or 0)
            count = int(args.get("RequestedCount") or 0)
        except ValueError as e:
            raise didl.SoapError(402, "Invalid Args") from e
        async with self.maker() as session:
            tree = await self._tree(session)
            if tree is None:
                objs, total = [], 0
                if flag == "BrowseMetadata" and oid == "0":
                    objs, total = [didl.Obj("0", "-1", "root", "object.container", True, 0)], 1
                elif oid != "0":
                    raise didl.SoapError(701, "No such object")
                update = 0
            else:
                try:
                    if flag == "BrowseMetadata":
                        objs, total = [await tree.meta(oid)], 1
                    elif flag == "BrowseDirectChildren":
                        objs, total = await tree.children(oid, start, count)
                    else:
                        raise didl.SoapError(402, "Invalid Args")
                except NotFound as e:
                    raise didl.SoapError(701, "No such object") from e
                update = await tree.update_id()
        return [
            ("Result", didl.didl(objs)),
            ("NumberReturned", len(objs)),
            ("TotalMatches", total),
            ("UpdateID", update),
        ]

    # -- events -------------------------------------------------------------------------

    def _subscribe(self, req: Request, writer, key: str) -> None:
        if req.method == "UNSUBSCRIBE":
            self._send(writer, "200 OK", b"", "text/plain")
            return
        sid = req.headers.get("sid") or f"uuid:{uuid.uuid4()}"
        self._send(
            writer, "200 OK", b"", "text/plain", extra=[("SID", sid), ("TIMEOUT", "Second-1800")]
        )
        callback = req.headers.get("callback", "").strip().strip("<>").split("><")[0]
        if not req.headers.get("sid") and callback:
            task = asyncio.get_running_loop().create_task(
                self._first_event(req.peer, callback, sid, key)
            )
            self.sessions.add(task)
            task.add_done_callback(self.sessions.discard)

    async def _first_event(self, peer: str, callback: str, sid: str, key: str) -> None:
        """Het begin-event (SEQ 0). Alleen naar het toestel dat zich abonneerde: een callback
        naar een ander adres gaat niet weg."""
        parts = urlsplit(callback)
        if parts.scheme != "http" or parts.hostname != peer:
            return
        if key == "cds":
            values: list[tuple[str, str | int]] = [
                ("SystemUpdateID", 0),
                ("ContainerUpdateIDs", ""),
            ]
        elif key == "cms":
            values = [
                ("SourceProtocolInfo", ""),
                ("SinkProtocolInfo", ""),
                ("CurrentConnectionIDs", "0"),
            ]
        else:
            return
        await asyncio.sleep(0.5)
        with contextlib.suppress(httpx.HTTPError, OSError):
            async with httpx.AsyncClient(trust_env=False, timeout=5.0) as client:
                await client.request(
                    "NOTIFY",
                    callback,
                    content=didl.event_body(values).encode(),
                    headers={
                        "Content-Type": 'text/xml; charset="utf-8"',
                        "NT": "upnp:event",
                        "NTS": "upnp:propchange",
                        "SID": sid,
                        "SEQ": "0",
                    },
                )

    # -- bestanden ----------------------------------------------------------------------

    async def _lookup(self, kind: str, rest: str) -> File | None:
        key = (kind, rest)
        hit = self._files.get(key)
        if hit is not None and time.monotonic() - hit[0] < FILE_TTL_S:
            return hit[1]
        async with self.maker() as session:
            tree = await self._tree(session)
            if tree is None:
                return None
            try:
                if kind == "m":
                    found = await tree.file(rest.partition(".")[0])
                elif kind == "sub":
                    found = await tree.subtitle(rest.partition(".")[0])
                else:
                    art_kind, _, obj = rest.partition("/")
                    found = await tree.art(art_kind, obj.partition(".")[0])
            except NotFound:
                return None
        if len(self._files) > 2000:
            self._files.clear()
        self._files[key] = (time.monotonic(), found)
        return found

    async def _file(self, req: Request, writer, kind: str, rest: str) -> bool:
        found = await self._lookup(kind, rest)
        head_only = req.method == "HEAD"
        if found is None:
            self._send(writer, "404 Not Found", b"", "text/plain", head_only=head_only)
            return True
        size = found.size
        mode = "Streaming" if kind == "m" else "Interactive"
        extra = [
            ("Accept-Ranges", "bytes"),
            ("transferMode.dlna.org", mode),
            ("contentFeatures.dlna.org", didl.FEATURES if kind == "m" else "*"),
        ]
        if kind == "m" and found.subtitle is not None:
            node = rest.partition(".")[0]
            extra.append(("CaptionInfo.sec", f"{self.base}/sub/{node}.srt"))
        start, end = 0, size - 1
        status = "200 OK"
        if "range" in req.headers and size > 0:
            got = parse_range(req.headers["range"], size)
            if got is None:
                self._send(
                    writer,
                    "416 Range Not Satisfiable",
                    b"",
                    "text/plain",
                    extra=[("Content-Range", f"bytes */{size}")],
                    head_only=head_only,
                )
                return True
            start, end = got
            status = "206 Partial Content"
            extra.append(("Content-Range", f"bytes {start}-{end}/{size}"))
        length = max(0, end - start + 1)
        headers = [("Content-Type", found.mime), ("Content-Length", str(length)), *extra]
        writer.write(self._head(status, headers))
        if head_only or length == 0:
            return True
        await writer.drain()
        f = await anyio.to_thread.run_sync(open, found.path, "rb")
        try:
            loop = asyncio.get_running_loop()
            await loop.sendfile(writer.transport, f, start, length, fallback=True)
        finally:
            f.close()
        return True


async def start(settings: Settings, conf: Conf, host: str) -> tuple[asyncio.Server, Server]:
    server = Server(settings, conf, host)
    listener = await asyncio.start_server(server.handle, None, conf.port, limit=MAX_HEAD)
    return listener, server


async def serve(settings: Settings) -> None:
    """De taak van de plugin: HTTP en SSDP met de instellingen van nu, opnieuw starten als die
    veranderen. Stopt (geannuleerd) als de plugin uit gaat."""
    listener: asyncio.Server | None = None
    server: Server | None = None
    ssdp_task: asyncio.Task | None = None
    current: tuple[Conf, str] | None = None

    async def stop() -> None:
        nonlocal listener, server, ssdp_task
        if ssdp_task is not None:
            ssdp_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await ssdp_task
        if listener is not None:
            listener.close()
        if server is not None:
            for task in list(server.sessions):
                task.cancel()
        listener, server, ssdp_task = None, None, None

    try:
        while True:
            maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
            state = await plugins.read_or_none(maker)
            if state is None:
                await asyncio.sleep(CHECK_S)
                continue
            conf = conf_of(state)
            if conf.node and conf.node != settings.node_name:
                if current is not None:
                    await stop()
                    current = None
                await asyncio.sleep(CHECK_S)
                continue
            host = conf.address or _ipv4(str(settings.lan_address or "")) or guess_ip()
            if (conf, host) != current:
                await stop()
                listener, server = await start(settings, conf, host)
                ssdp = Ssdp(host, server.udn, f"{server.base}/desc.xml", server.allowed)
                ssdp_task = asyncio.get_running_loop().create_task(ssdp.run())
                current = (conf, host)
                log.info("dlna: %s op %s:%s", conf.name, host, conf.port)
            if ssdp_task is not None and ssdp_task.done() and not ssdp_task.cancelled():
                err = ssdp_task.exception()
                if err is not None:
                    log.warning(
                        "dlna: ssdp stopped (%s); only via %s from now on",
                        err,
                        server and server.base,
                    )
                ssdp_task = None
            await asyncio.sleep(CHECK_S)
    finally:
        await stop()
