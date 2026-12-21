"""Een feed of een aflevering ophalen bij de bron, zoals de agenda-abonnementen
(app/subscriptions.py): alleen http(s), hooguit zoveel bytes, en geen adres in het eigen
netwerk tenzij een beheerder het vraagt (anders kon elke gebruiker via de server het LAN
aftasten). Elke doorverwijzing wordt opnieuw nagekeken."""

from __future__ import annotations

import ipaddress
import os
import socket
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import anyio
import httpx

from app import netguard

TIMEOUT_S = 20.0
FEED_MAX_BYTES = 20_000_000
AUDIO_MAX_BYTES = 2_000_000_000
MAX_REDIRECTS = 8
USER_AGENT = "Platform-Podcasts/1.0"


class FetchError(Exception):
    """Het adres kan niet; de tekst is voor de gebruiker."""


def clean_url(url: str) -> str:
    url = url.strip()
    for scheme in ("feed://", "pcast://", "itpc://", "podcast://"):
        if url.lower().startswith(scheme):
            url = "https://" + url[len(scheme) :]
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise FetchError("Geef een adres dat met https:// begint")
    if parts.username or parts.password:
        raise FetchError("Een adres met een wachtwoord erin kan niet")
    return url


async def check_host(url: str, allow_lan: bool) -> None:
    host = urlsplit(url).hostname or ""
    try:
        infos = await anyio.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise FetchError(f"{host} is niet te vinden") from exc
    for info in infos:
        ip = ipaddress.ip_address(str(info[4][0]).split("%")[0])
        if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise FetchError("Dat adres kan niet")
        if not ip.is_global and not allow_lan:
            raise FetchError("Een adres in het eigen netwerk kan alleen de beheerder kiezen")


@dataclass
class Page:
    body: bytes
    url: str
    etag: str | None
    modified: str | None


def _client(allow_lan: bool) -> httpx.AsyncClient:
    # The transport connects only to the address it checked (no DNS rebinding past check_host)
    return httpx.AsyncClient(
        timeout=TIMEOUT_S,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
        trust_env=False,
        transport=netguard.transport(allow_lan),
    )


async def feed(
    url: str, *, allow_lan: bool = False, etag: str | None = None, modified: str | None = None
) -> Page | None:
    """De feed achter het adres; None als de bron met 304 zegt dat er niets veranderde."""
    url = clean_url(url)
    headers = {"Accept": "application/rss+xml, application/atom+xml, text/xml, */*;q=0.5"}
    if etag:
        headers["If-None-Match"] = etag
    if modified:
        headers["If-Modified-Since"] = modified
    async with _client(allow_lan) as client:
        for _ in range(MAX_REDIRECTS + 1):
            await check_host(url, allow_lan)
            try:
                async with client.stream("GET", url, headers=headers) as r:
                    if r.is_redirect and "location" in r.headers:
                        url = clean_url(urljoin(url, r.headers["location"]))
                        continue
                    if r.status_code == 304 and (etag or modified):
                        return None
                    if r.status_code != 200:
                        raise FetchError(f"Het adres gaf {r.status_code}")
                    chunks, size = [], 0
                    async for chunk in r.aiter_bytes():
                        size += len(chunk)
                        if size > FEED_MAX_BYTES:
                            raise FetchError("De feed is te groot")
                        chunks.append(chunk)
                    return Page(
                        body=b"".join(chunks),
                        url=url,
                        etag=(r.headers.get("etag") or "")[:300] or None,
                        modified=(r.headers.get("last-modified") or "")[:100] or None,
                    )
            except httpx.HTTPError as exc:
                raise FetchError("Het adres reageert niet") from exc
    raise FetchError("Te veel doorverwijzingen")


async def download(url: str, target: Path, *, allow_lan: bool = False) -> tuple[int, str]:
    """Haalt de audio naar `target` (eerst als .part, dan hernoemd). Geeft (bytes, mime)."""
    url = clean_url(url)
    part = target.with_name(target.name + ".part")
    async with _client(allow_lan) as client:
        for _ in range(MAX_REDIRECTS + 1):
            await check_host(url, allow_lan)
            try:
                async with client.stream("GET", url, timeout=httpx.Timeout(60.0)) as r:
                    if r.is_redirect and "location" in r.headers:
                        url = clean_url(urljoin(url, r.headers["location"]))
                        continue
                    if r.status_code != 200:
                        raise FetchError(f"Het adres gaf {r.status_code}")
                    mime = (r.headers.get("content-type") or "").split(";")[0].strip()[:100]
                    size = 0
                    async with await anyio.open_file(part, "wb") as out:
                        async for chunk in r.aiter_bytes(1 << 20):
                            size += len(chunk)
                            if size > AUDIO_MAX_BYTES:
                                raise FetchError("De aflevering is te groot")
                            await out.write(chunk)
                    if size == 0:
                        raise FetchError("De aflevering is leeg")
                    await anyio.to_thread.run_sync(os.replace, part, target)
                    return size, mime
            except httpx.HTTPError as exc:
                raise FetchError("Het adres reageert niet") from exc
            finally:
                if part.exists():
                    part.unlink(missing_ok=True)
    raise FetchError("Te veel doorverwijzingen")


async def open_stream(
    url: str, *, headers: dict[str, str] | None = None, allow_lan: bool = False
) -> tuple[httpx.AsyncClient, httpx.Response]:
    """Opent het adres om door te geven (de audio van een aflevering die niet op de server staat,
    of een hoes). De aanroeper sluit het antwoord en de client. FetchError als het niet kan."""
    url = clean_url(url)
    client = _client(allow_lan)
    try:
        for _ in range(MAX_REDIRECTS + 1):
            await check_host(url, allow_lan)
            request = client.build_request("GET", url, headers=headers or {})
            try:
                response = await client.send(request, stream=True)
            except httpx.HTTPError as exc:
                raise FetchError("Het adres reageert niet") from exc
            if response.is_redirect and "location" in response.headers:
                await response.aclose()
                url = clean_url(urljoin(url, response.headers["location"]))
                continue
            return client, response
        raise FetchError("Te veel doorverwijzingen")
    except BaseException:
        await client.aclose()
        raise
