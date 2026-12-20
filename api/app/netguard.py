"""Outbound requests to an address that a user typed in.

Some features fetch from a server the user names: an ntfy server, or the old app that an
import reads from (wger, LubeLogger, Plant-it, Nextcloud Cookbook). Without a check, any
logged-in user could make the platform send requests into the home network (a router, the
hypervisor, another container) and read part of the answer back. The rule is the same as for
podcasts and calendar subscriptions: only an admin may choose an address in the own network.

`hooks(allow_lan)` gives the event hooks for an httpx client. For everyone else every request
(also each redirect) first resolves the host, and refuses it when any of its addresses is not
a public one (private, loopback, link-local such as cloud metadata, multicast, reserved).
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Awaitable, Callable
from typing import Any

import anyio
import httpx


class Refused(httpx.RequestError):
    """The address is in the own network (or cannot be resolved) and the user is no admin."""


async def check_host(host: str) -> None:
    """Refuses a host that resolves to anything other than public addresses."""
    host = host.strip("[]")
    try:
        infos = await anyio.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise Refused(f"{host} cannot be resolved") from exc
    for info in infos:
        ip = ipaddress.ip_address(str(info[4][0]).split("%")[0])
        if not ip.is_global:
            raise Refused(f"{host} is an address in the own network")


async def _guard(request: httpx.Request) -> None:
    try:
        await check_host(request.url.host)
    except Refused as exc:
        exc.request = request
        raise


def hooks(allow_lan: bool) -> dict[str, list[Callable[[Any], Awaitable[None]]]]:
    """Event hooks for httpx.AsyncClient: none for an admin, the address check otherwise."""
    return {} if allow_lan else {"request": [_guard]}
