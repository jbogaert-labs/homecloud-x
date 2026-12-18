"""SSDP (UPnP Device Architecture 1.0, hoofdstuk 1): gevonden worden in het LAN.

Eén UDP-socket op poort 1900, lid van 239.255.255.250 op de interface van `host`. Een M-SEARCH
voor ons (ssdp:all, upnp:rootdevice, onze uuid, MediaServer of een van onze diensten) krijgt na
een korte willekeurige pauze (hooguit MX, hooguit 2 s) een antwoord per type, unicast terug.
Elke ANNOUNCE_S een NOTIFY ssdp:alive voor alle types (twee keer: UDP raakt wel eens iets kwijt),
en bij het stoppen ssdp:byebye.
"""

from __future__ import annotations

import asyncio
import contextlib
import email.utils
import logging
import random
import socket
import struct
from collections.abc import Callable

from app.dlna.didl import DEVICE_TYPE, SERVER, SERVICES

log = logging.getLogger("app.dlna.ssdp")

GROUP = "239.255.255.250"
PORT = 1900
MAX_AGE = 1800
ANNOUNCE_S = 900.0


def types(udn: str) -> list[tuple[str, str]]:
    """(NT/ST, USN) voor alles wat we aankondigen."""
    out = [("upnp:rootdevice", f"{udn}::upnp:rootdevice"), (udn, udn)]
    for st in (DEVICE_TYPE, *(s for s, _ in SERVICES.values())):
        out.append((st, f"{udn}::{st}"))
    return out


def notify(udn: str, location: str, nts: str) -> list[bytes]:
    out = []
    for nt, usn in types(udn):
        lines = [
            "NOTIFY * HTTP/1.1",
            f"HOST: {GROUP}:{PORT}",
            f"CACHE-CONTROL: max-age={MAX_AGE}",
            f"LOCATION: {location}",
            f"NT: {nt}",
            f"NTS: {nts}",
            f"SERVER: {SERVER}",
            f"USN: {usn}",
        ]
        out.append(("\r\n".join(lines) + "\r\n\r\n").encode())
    return out


def parse(data: bytes) -> tuple[str, dict[str, str]]:
    """(eerste regel, headers met kleine letters) van een SSDP-bericht."""
    text = data.decode("utf-8", "replace")
    head, *rest = text.split("\r\n")
    headers: dict[str, str] = {}
    for line in rest:
        name, sep, value = line.partition(":")
        if sep:
            headers[name.strip().lower()] = value.strip()
    return head.strip(), headers


def answers(udn: str, location: str, st: str) -> list[bytes]:
    """De antwoorden op een M-SEARCH voor `st` (leeg als het niet voor ons is)."""
    wanted = [(t, usn) for t, usn in types(udn) if st in ("ssdp:all", t)]
    date = email.utils.formatdate(usegmt=True)
    out = []
    for t, usn in wanted:
        lines = [
            "HTTP/1.1 200 OK",
            f"CACHE-CONTROL: max-age={MAX_AGE}",
            f"DATE: {date}",
            "EXT:",
            f"LOCATION: {location}",
            f"SERVER: {SERVER}",
            f"ST: {t}",
            f"USN: {usn}",
            "Content-Length: 0",
        ]
        out.append(("\r\n".join(lines) + "\r\n\r\n").encode())
    return out


class _Protocol(asyncio.DatagramProtocol):
    def __init__(self, owner: Ssdp) -> None:
        self.owner = owner
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport) -> None:  # type: ignore[override]
        self.transport = transport

    def datagram_received(self, data: bytes, addr) -> None:  # type: ignore[override]
        self.owner.received(data, addr)


class Ssdp:
    def __init__(self, host: str, udn: str, location: str, allowed: Callable[[str], bool]) -> None:
        self.host, self.udn, self.location, self.allowed = host, udn, location, allowed
        self.protocol: _Protocol | None = None
        self._tasks: set[asyncio.Task] = set()

    def _socket(self) -> socket.socket:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            with contextlib.suppress(OSError):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        sock.bind(("", PORT))
        iface = socket.inet_aton(self.host)
        member = struct.pack("4s4s", socket.inet_aton(GROUP), iface)
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, member)
        except OSError:
            # Bv. geen multicast-route in een container zonder host-netwerk: dan alleen unicast
            log.warning("ssdp: kan 239.255.255.250 niet volgen op %s", self.host)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, iface)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
        sock.setblocking(False)
        return sock

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        _, protocol = await loop.create_datagram_endpoint(
            lambda: _Protocol(self), sock=self._socket()
        )
        self.protocol = protocol

    def _send(self, data: bytes, addr: tuple[str, int]) -> None:
        if self.protocol is not None and self.protocol.transport is not None:
            with contextlib.suppress(OSError):
                self.protocol.transport.sendto(data, addr)

    async def announce(self, nts: str = "ssdp:alive") -> None:
        for _ in range(2):
            for msg in notify(self.udn, self.location, nts):
                self._send(msg, (GROUP, PORT))
            await asyncio.sleep(0.2)

    def received(self, data: bytes, addr: tuple[str, int]) -> None:
        if not data.startswith(b"M-SEARCH"):
            return
        _, headers = parse(data[:4096])
        if headers.get("man", "").strip('"') != "ssdp:discover":
            return
        st = headers.get("st", "")
        replies = answers(self.udn, self.location, st)
        if not replies or not self.allowed(addr[0]):
            return
        try:
            mx = max(0, min(int(headers.get("mx", "1")), 2))
        except ValueError:
            mx = 1
        # Verspreid over MX (unicast-M-SEARCH zonder MX: meteen)
        delay = random.uniform(0, mx) if mx else 0.0
        task = asyncio.get_running_loop().create_task(self._reply(replies, addr, delay))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _reply(self, replies: list[bytes], addr: tuple[str, int], delay: float) -> None:
        await asyncio.sleep(delay)
        for msg in replies:
            self._send(msg, addr)

    async def run(self) -> None:
        """Aankondigen tot geannuleerd; dan byebye en sluiten."""
        await self.start()
        try:
            while True:
                await self.announce()
                await asyncio.sleep(ANNOUNCE_S)
        finally:
            with contextlib.suppress(Exception):
                for msg in notify(self.udn, self.location, "ssdp:byebye"):
                    self._send(msg, (GROUP, PORT))
            for task in list(self._tasks):
                task.cancel()
            if self.protocol is not None and self.protocol.transport is not None:
                self.protocol.transport.close()
