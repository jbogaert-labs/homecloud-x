"""WebDAV client for External storage (httpx): Nextcloud, ownCloud, Apache, rclone serve, a NAS.

webdavs is WebDAV over https. A certificate that the system trusts is checked as usual, with the
name the user typed. Any other certificate (self-signed is common on a home network) is remembered
the first time, like the key of an SFTP server: from then on the connection trusts exactly that
one, and refuses another (code host_key). A server that had a trusted certificate before may not
come back with an unknown one. The check happens in the TLS handshake, before the password goes.
Plain webdav sends the password unencrypted, the web app says so.

Signing in is Digest when the server offers it, otherwise Basic. Redirects are not followed: they
could point to an address that extern.guard did not check.

WebDAV has no standard way to continue an upload halfway (can_resume is False), so that starts
again; a download does continue (Range).
"""

from __future__ import annotations

import asyncio
import hashlib
import posixpath
import socket
import ssl
import xml.etree.ElementTree as ET
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import httpx

from app.extern.base import (
    CHUNK,
    TIMEOUT,
    Backend,
    ExternError,
    Progress,
    RemoteEntry,
    file_chunks,
)

# host_key of a server whose certificate the system trusts
TRUSTED = "trusted"
LIST_BYTES = 64 * 1024 * 1024
_PROPS = (
    b'<?xml version="1.0" encoding="utf-8"?><d:propfind xmlns:d="DAV:"><d:prop>'
    b"<d:resourcetype/><d:getcontentlength/><d:getlastmodified/></d:prop></d:propfind>"
)
_CODES = {
    401: "auth",
    403: "denied",
    404: "not_found",
    405: "unsupported",
    409: "not_found",  # the folder above it does not exist
    412: "exists",
    423: "denied",
    501: "unsupported",
    507: "no_room",
}


def _fail(r: httpx.Response) -> ExternError:
    return ExternError(_CODES.get(r.status_code, "server"), f"http {r.status_code}")


def _net(e: Exception) -> ExternError:
    return ExternError("unreachable", type(e).__name__)


def _time(text: str | None) -> datetime | None:
    try:
        at = parsedate_to_datetime(text or "")
    except (ValueError, TypeError):
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def parse_multistatus(data: bytes) -> list[tuple[str, RemoteEntry]]:
    """The answer of PROPFIND: (path on the server, entry)."""
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ExternError("server", "xml")
    try:
        tree = ET.fromstring(data)
    except ET.ParseError:
        raise ExternError("server", "xml") from None
    out = []
    for item in tree.iter("{DAV:}response"):
        href = (item.findtext("{DAV:}href") or "").strip()
        path = "/" + unquote(urlsplit(href).path).strip("/")
        is_dir = item.find(".//{DAV:}resourcetype/{DAV:}collection") is not None
        size = (item.findtext(".//{DAV:}getcontentlength") or "").strip()
        out.append(
            (
                path,
                RemoteEntry(
                    posixpath.basename(path) or "/",
                    is_dir,
                    int(size) if size.isdecimal() and not is_dir else 0,
                    _time(item.findtext(".//{DAV:}getlastmodified")),
                ),
            )
        )
    return out


def _handshake(address: str, port: int, name: str, context: ssl.SSLContext) -> bytes:
    with socket.create_connection((address, port), TIMEOUT) as raw:
        with context.wrap_socket(raw, server_hostname=name) as tls:
            return tls.getpeercert(binary_form=True) or b""


class WebdavBackend(Backend):
    can_resume = False

    def __init__(
        self,
        address: str,
        port: int,
        name: str,
        username: str,
        password: str,
        tls: bool,
        host_key: str = "",
    ) -> None:
        self.address, self.name = address.strip("[]"), name.strip("[]")
        self.tls = tls
        self.port = port or (443 if tls else 80)
        self.username, self.password = username, password
        self.host_key = host_key
        self.seen_host_key = ""
        self._client: httpx.AsyncClient | None = None
        self._auth: httpx.Auth | None = None

    # -- connecting --------------------------------------------------------------------------

    def _context(self) -> ssl.SSLContext:
        """The TLS context for this server (in a thread: it makes a connection)."""
        context = httpx.create_ssl_context()
        try:
            _handshake(self.address, self.port, self.name, context)
        except ssl.SSLCertVerificationError:
            pass
        else:
            self.seen_host_key = TRUSTED
            return context
        if self.host_key == TRUSTED:
            raise ExternError("host_key")
        probe = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        probe.minimum_version = ssl.TLSVersion.TLSv1_2
        probe.check_hostname = False
        probe.verify_mode = ssl.CERT_NONE
        der = _handshake(self.address, self.port, self.name, probe)
        self.seen_host_key = hashlib.sha256(der).hexdigest()
        if self.host_key and self.host_key != self.seen_host_key:
            raise ExternError("host_key")
        # Only this one certificate is good from here on, whatever answers next
        pinned = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        pinned.minimum_version = ssl.TLSVersion.TLSv1_2
        pinned.check_hostname = False
        pinned.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
        pinned.load_verify_locations(cadata=der)
        return pinned

    async def connect(self) -> None:
        verify: ssl.SSLContext | bool = True
        if self.tls:
            try:
                verify = await asyncio.to_thread(self._context)
            except OSError as e:
                raise _net(e) from None
        self._client = httpx.AsyncClient(
            transport=httpx.AsyncHTTPTransport(verify=verify),
            timeout=httpx.Timeout(TIMEOUT, read=120),
            follow_redirects=False,
        )
        # Ask first without a password: the answer says which way of signing in the server wants
        r = await self._request("OPTIONS", "/", allow=(401, 403, 404, 405, 501))
        if self.username or self.password:
            offers = [h.lower() for h in r.headers.get_list("www-authenticate")]
            digest = any(h.startswith("digest") or ", digest " in h for h in offers)
            self._auth = (
                httpx.DigestAuth(self.username, self.password)
                if digest
                else httpx.BasicAuth(self.username, self.password)
            )

    async def close(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()

    def _url(self, path: str, folder: bool = False) -> str:
        host = f"[{self.address}]" if ":" in self.address else self.address
        tail = quote(path) + ("/" if folder and path != "/" else "")
        return f"{'https' if self.tls else 'http'}://{host}:{self.port}{tail}"

    def _host(self) -> str:
        host = f"[{self.name}]" if ":" in self.name else self.name
        return host if self.port == (443 if self.tls else 80) else f"{host}:{self.port}"

    def _build(self, method: str, path: str, folder: bool, headers: dict, **kw) -> httpx.Request:
        if self._client is None:
            raise ExternError("unreachable")
        # The connection goes to the checked address; the server and the certificate see the name
        extensions = {"sni_hostname": self.name} if self.tls else {}
        return self._client.build_request(
            method, self._url(path, folder), headers={"Host": self._host(), **headers},
            extensions={**extensions, "timeout": self._client.timeout.as_dict()}, **kw,
        )  # fmt: skip

    async def _send(self, request: httpx.Request, stream: bool = False) -> httpx.Response:
        assert self._client is not None
        try:
            return await self._client.send(request, auth=self._auth, stream=stream)
        except (httpx.HTTPError, httpx.StreamError, OSError) as e:
            raise _net(e) from None

    async def _request(
        self,
        method: str,
        path: str,
        *,
        folder: bool = False,
        headers: dict | None = None,
        allow: tuple[int, ...] = (),
        content: bytes | None = None,
    ) -> httpx.Response:
        r = await self._send(self._build(method, path, folder, headers or {}, content=content),
                             stream=True)  # fmt: skip
        try:
            body = bytearray()
            async for chunk in r.aiter_bytes():
                body += chunk
                if len(body) > LIST_BYTES:
                    raise ExternError("server", "answer too large")
        except (httpx.HTTPError, httpx.StreamError) as e:
            raise _net(e) from None
        finally:
            await r.aclose()
        if not r.is_success and r.status_code not in allow:
            raise _fail(r)
        return httpx.Response(r.status_code, headers=_plain(r.headers), content=bytes(body))

    # -- files ---------------------------------------------------------------------------------

    async def _propfind(self, path: str, depth: int) -> list[tuple[str, RemoteEntry]]:
        # Many servers redirect a folder without a slash at the end, and refuse a file with one
        headers = {"Depth": str(depth), "Content-Type": "application/xml; charset=utf-8"}
        r = await self._request("PROPFIND", path, folder=depth == 1, headers=headers,
                                content=_PROPS, allow=(301, 302, 307, 308))  # fmt: skip
        if r.is_redirect:
            r = await self._request("PROPFIND", path, folder=depth != 1, headers=headers,
                                    content=_PROPS)  # fmt: skip
        if r.status_code != 207:
            raise ExternError("unsupported", "no webdav")
        return parse_multistatus(r.content)

    async def list(self, path: str) -> list[RemoteEntry]:
        out = []
        for where, entry in await self._propfind(path, 1):
            if where == path:
                if not entry.is_dir:
                    raise ExternError("not_dir")
            elif posixpath.dirname(where) == path:
                out.append(entry)
        return out

    async def stat(self, path: str) -> RemoteEntry:
        found = await self._propfind(path, 0)
        if not found:
            raise ExternError("not_found")
        return found[0][1]

    async def read(self, path: str, offset: int = 0) -> AsyncIterator[bytes]:
        headers = {"Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        r = await self._send(self._build("GET", path, False, headers), stream=True)
        try:
            if r.status_code == 416:
                return  # nothing after this byte
            if not r.is_success:
                raise _fail(r)
            skip = offset if r.status_code != 206 else 0
            async for chunk in r.aiter_bytes(CHUNK):
                if skip >= len(chunk):
                    skip -= len(chunk)
                    continue
                yield chunk[skip:]
                skip = 0
        except (httpx.HTTPError, httpx.StreamError) as e:
            raise _net(e) from None
        finally:
            await r.aclose()

    async def write(
        self, path: str, src: Path, offset: int = 0, progress: Progress | None = None
    ) -> None:
        if offset:
            raise ExternError("unsupported", "offset")

        async def body() -> AsyncIterator[bytes]:
            async for chunk in file_chunks(src, CHUNK):
                yield chunk
                if progress:
                    progress(len(chunk))

        if isinstance(self._auth, httpx.DigestAuth):
            # Digest needs a nonce, and a streamed body can be sent only once: get it first
            await self._request("PROPFIND", posixpath.dirname(path) or "/", folder=True,
                                headers={"Depth": "0"}, content=_PROPS)  # fmt: skip
        size = (await asyncio.to_thread(src.stat)).st_size
        headers = {"Content-Length": str(size), "Content-Type": "application/octet-stream"}
        r = await self._send(self._build("PUT", path, False, headers, content=body()))
        if not r.is_success:
            raise _fail(r)

    async def mkdir(self, path: str) -> None:
        r = await self._request("MKCOL", path, folder=True, allow=(405,))
        if r.status_code == 405:
            raise ExternError("exists")

    async def remove(self, path: str, is_dir: bool) -> None:
        await self._request("DELETE", path, folder=is_dir)

    async def remove_tree(self, path: str) -> None:
        # DELETE takes a folder with everything in it
        await self.remove(path, (await self.stat(path)).is_dir)

    async def rename(self, old: str, new: str) -> None:
        is_dir = (await self.stat(old)).is_dir
        target = f"{'https' if self.tls else 'http'}://{self._host()}{quote(new)}"
        await self._request("MOVE", old, folder=is_dir,
                            headers={"Destination": target + ("/" if is_dir else ""),
                                     "Overwrite": "F"})  # fmt: skip


def _plain(headers: httpx.Headers) -> list[tuple[str, str]]:
    """The headers of an answer whose body has already been decoded."""
    return [(k, v) for k, v in headers.multi_items()
            if k not in ("content-encoding", "content-length", "transfer-encoding")]  # fmt: skip
