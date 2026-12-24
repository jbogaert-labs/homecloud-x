"""Outbound requests to an address that a user typed in.

Some features fetch from a server the user names: an ntfy server, or the old app that an
import reads from (wger, LubeLogger, Plant-it, Nextcloud Cookbook). Without a check, any
logged-in user could make the platform send requests into the home network (a router, the
hypervisor, another container) and read part of the answer back. The rule is the same as for
podcasts and calendar subscriptions: only an admin may choose an address in the own network.

`transport(allow_lan)` is the transport for an httpx client that fetches such an address. For
everyone but an admin it resolves the host once, refuses it when any address is not a public
one (private, loopback, link-local such as cloud metadata, shared 100.64/10, multicast,
reserved, also when wrapped in IPv6: mapped, 6to4, Teredo, NAT64), and then connects to the
address it checked. So a DNS name that answers with a public address for the check and an
internal one for the connection (DNS rebinding) cannot get through. Every redirect is a new
connection and is checked the same way. TLS still verifies the certificate for the host name.

`hooks(allow_lan)` (event hooks) refuses before the request leaves, on top of `transport`; it is
not enough on its own. `connect` is the same for code that opens a socket in a thread (mail,
FTP), `sync_transport` for httpx.Client.

Every module that opens a connection is on a list in tests/test_outgoing.py, with the reason why
its address is safe. A new one fails that test until it uses this module or is added there.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Awaitable, Callable
from typing import Any

import anyio
import httpcore
import httpx


class Refused(httpx.RequestError):
    """The address is in the own network (or cannot be resolved) and the user is no admin."""


NAT64 = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))


def _unwrap(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> list[Any]:
    """The address and the IPv4 address wrapped in it (mapped, 6to4, Teredo, NAT64)."""
    out: list[Any] = [ip]
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            out.append(ip.ipv4_mapped)
        if ip.sixtofour is not None:
            out.append(ip.sixtofour)
        if ip.teredo is not None:
            out.extend(ip.teredo)
        if any(ip in net for net in NAT64):
            out.append(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    return out


def public(text: str) -> bool:
    """A public unicast address (and so is everything wrapped in it)."""
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    if "%" in text:
        return False
    return all(
        a.is_global and not a.is_multicast and not a.is_unspecified and not a.is_reserved
        for a in _unwrap(ip)
    )


async def addresses(host: str, port: int = 0) -> list[str]:
    """The addresses of host, all public; Refused otherwise."""
    host = host.strip("[]")
    try:
        infos = await anyio.getaddrinfo(host, port or None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise Refused(f"{host} cannot be resolved") from exc
    return _all_public(host, infos)


def _all_public(host: str, infos: Any) -> list[str]:
    found = list(dict.fromkeys(str(info[4][0]) for info in infos))
    if not found:
        raise Refused(f"{host} cannot be resolved")
    for ip in found:
        if not public(ip):
            raise Refused(f"{host} is an address in the own network")
    return found


def addresses_sync(host: str, port: int = 0) -> list[str]:
    """`addresses` for code in a thread or a process of its own."""
    host = host.strip("[]")
    try:
        infos = socket.getaddrinfo(host, port or None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise Refused(f"{host} cannot be resolved") from exc
    return _all_public(host, infos)


def connect(host: str, port: int, timeout: float | None, allow_lan: bool) -> socket.socket:
    """socket.create_connection, but only to a checked public address without allow_lan."""
    if allow_lan:
        return socket.create_connection((host, port), timeout)
    last: OSError | None = None
    for ip in addresses_sync(host, port):
        try:
            return socket.create_connection((ip, port), timeout)
        except OSError as exc:
            last = exc
    assert last is not None
    raise last


async def in_lan(host: str) -> bool:
    """Does the name point (also) into the own network? Unknown names do not."""
    try:
        infos = await anyio.getaddrinfo(host.strip("[]"), None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return False
    return any(not public(str(info[4][0])) for info in infos)


async def check_host(host: str) -> None:
    """Refuses a host that resolves to anything other than public addresses."""
    await addresses(host)


class _Backend(httpcore.AsyncNetworkBackend):
    """Connects only to the public address it resolved and checked itself."""

    def __init__(self) -> None:
        self._inner = httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 - the httpcore interface
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        last: Exception | None = None
        for ip in await addresses(host, port):
            try:
                return await self._inner.connect_tcp(
                    ip, port, timeout=timeout, local_address=local_address,
                    socket_options=socket_options,
                )  # fmt: skip
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last = exc
        assert last is not None
        raise last

    async def connect_unix_socket(self, path: str, timeout=None, socket_options=None):  # noqa: ASYNC109
        raise Refused("no local sockets")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class _HomeBackend(httpcore.AsyncNetworkBackend):
    """Connects to `host` at its address in the own network only; other names as usual."""

    def __init__(self, host: str) -> None:
        self._inner = httpcore.AnyIOBackend()
        self._host = host.strip("[]").lower()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 - the httpcore interface
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        targets = [host]
        if host.strip("[]").lower() == self._host:
            try:
                infos = await anyio.getaddrinfo(self._host, port, type=socket.SOCK_STREAM)
            except (OSError, UnicodeError) as exc:
                raise Refused(f"{host} cannot be resolved") from exc
            found = dict.fromkeys(str(info[4][0]) for info in infos)
            targets = [ip for ip in found if not public(ip)]
        last: Exception = Refused(f"{host} is not in the own network")
        for target in targets:
            try:
                return await self._inner.connect_tcp(
                    target, port, timeout=timeout, local_address=local_address,
                    socket_options=socket_options,
                )  # fmt: skip
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last = exc
        raise last

    async def connect_unix_socket(self, path: str, timeout=None, socket_options=None):  # noqa: ASYNC109
        raise Refused("no local sockets")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class _SyncBackend(httpcore.NetworkBackend):
    """_Backend for httpx.Client."""

    def __init__(self) -> None:
        self._inner = httpcore.SyncBackend()

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        last: Exception | None = None
        for ip in addresses_sync(host, port):
            try:
                return self._inner.connect_tcp(ip, port, timeout, local_address, socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last = exc
        assert last is not None
        raise last

    def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise Refused("no local sockets")

    def sleep(self, seconds: float) -> None:
        self._inner.sleep(seconds)


def sync_transport() -> httpx.HTTPTransport:
    """The transport for an httpx.Client that may only reach public addresses."""
    out = httpx.HTTPTransport()
    out._pool = httpcore.ConnectionPool(
        ssl_context=httpx.create_ssl_context(), network_backend=_SyncBackend()
    )
    return out


class GuardedTransport(httpx.AsyncHTTPTransport):
    """httpx.AsyncHTTPTransport that only connects to checked public addresses."""

    def __init__(
        self,
        *,
        verify: Any = True,
        http2: bool = False,
        retries: int = 0,
        backend: httpcore.AsyncNetworkBackend | None = None,
    ) -> None:
        super().__init__(verify=verify, http2=http2, retries=retries)
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(verify=verify),
            http1=True,
            http2=http2,
            retries=retries,
            network_backend=backend or _Backend(),
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        try:
            return await super().handle_async_request(request)
        except Refused as exc:
            exc.request = request
            raise


def transport(allow_lan: bool, **kw: Any) -> httpx.AsyncBaseTransport:
    """The transport for a client that fetches an address a user chose (see the module)."""
    return httpx.AsyncHTTPTransport(**kw) if allow_lan else GuardedTransport(**kw)


def home_transport(host: str) -> httpx.AsyncBaseTransport:
    """The transport for an address that counts as the own network (`in_lan`). What comes from it
    may name other addresses there, so it must really come from the own network: a name whose
    answer changes between the check and the connection is refused."""
    return GuardedTransport(backend=_HomeBackend(host))


async def _guard(request: httpx.Request) -> None:
    try:
        await check_host(request.url.host)
    except Refused as exc:
        exc.request = request
        raise


def guarded(allow_lan: bool) -> dict[str, Any]:
    """The arguments for httpx.AsyncClient: the transport and the hooks together."""
    return {"transport": transport(allow_lan), "event_hooks": hooks(allow_lan)}


def hooks(allow_lan: bool) -> dict[str, list[Callable[[Any], Awaitable[None]]]]:
    """Event hooks for httpx.AsyncClient: none for an admin, the address check otherwise."""
    return {} if allow_lan else {"request": [_guard]}
