"""A small, read-only client for the Proxmox VE API (plugin schijfbeheer, docs/disk-management.md).

Authentication is an API token (`Authorization: PVEAPIToken=<user>@<realm>!<id>=<secret>`), with
its own role that only has the audit privileges (Sys.Audit, VM.Audit, Datastore.Audit). What
this reads:

- GET /version                          the Proxmox version (connection test)
- GET /nodes                            the nodes of the (cluster) host
- GET /nodes/{node}/disks/list          physical disks: model, serial, size, type, SMART health,
                                        wearout, what uses the disk
- GET /nodes/{node}/disks/zfs           ZFS pools: size, allocated, free, fragmentation, health
- GET /nodes/{node}/storage             Proxmox storages (where a new mount point can live)
- GET /nodes/{node}/lxc (+ /{id}/config) the containers and their root disk and mount points

Certificates. Proxmox uses its own CA by default, so a normal check fails. With a fingerprint
(SHA-256 of the node certificate, as shown under Node → System → Certificates) this client first
fetches the certificate without sending anything, compares the fingerprint, and only then
connects with a TLS context that trusts exactly that certificate. The token never reaches a
server with a different certificate. Without a fingerprint the system CAs apply (a valid
certificate, e.g. from ACME). A TLS failure returns the fingerprint the server showed, so an
admin can compare it with Proxmox and paste it into the plugin options.

Errors are PveError with a fixed code and a Dutch text (the web app translates on code); the
token secret never appears in an error or log.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import ssl
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

TIMEOUT = 20.0
AGENT = "platform-schijfbeheer"
# At most this many container configs at the same time per node
CONFIG_CONCURRENCY = 8
CACHE_S = 15.0
_transport: httpx.AsyncBaseTransport | None = None  # tests

TOKEN_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}@[A-Za-z0-9._-]{1,64}![A-Za-z][A-Za-z0-9._-]{1,63}$")
NODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,62}$")
_URL = re.compile(r"^https://[A-Za-z0-9.\-\[\]:]{1,253}$")
_FORBIDDEN = re.compile(r"Permission check failed \(([^,()]{1,200}), ([^()]{1,100})\)")
_SIZE = re.compile(r"^(\d+(?:\.\d+)?)([KMGT]?)$")
_UNITS = {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}


class PveError(Exception):
    """A fixed error for the API: code, Dutch text, HTTP status and parameters."""

    def __init__(self, code: str, message: str, status: int = 502, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.params = params


@dataclass(frozen=True)
class Target:
    url: str
    token_id: str
    secret: str
    fingerprint: str  # 64 lowercase hex characters, or "" for the system CAs

    @property
    def ready(self) -> bool:
        return bool(self.url and self.token_id and self.secret)


def normalize_fingerprint(value: str) -> str:
    """A SHA-256 fingerprint as 64 lowercase hex characters ("" stays ""), or PveError. Takes
    the form Proxmox shows (AB:CD:…) and plain hex."""
    raw = re.sub(r"[\s:]", "", value or "").lower()
    if raw.startswith("sha256"):
        raw = raw.removeprefix("sha256").lstrip("=")
    if not raw:
        return ""
    if not re.fullmatch(r"[0-9a-f]{64}", raw):
        raise PveError(
            "schijfbeheer_fingerprint_format",
            "Geef de SHA-256-vingerafdruk zoals Proxmox hem toont (64 tekens, bv. AB:CD:…)",
            422,
        )
    return raw


def show_fingerprint(hex64: str) -> str:
    """AB:CD:… as Proxmox shows it."""
    return ":".join(hex64[i : i + 2] for i in range(0, len(hex64), 2)).upper()


def clean_url(url: str) -> str:
    """The Proxmox address (https, host and optional port, no path), or PveError."""
    url = (url or "").strip().rstrip("/")
    if url.endswith("/api2/json"):
        url = url.removesuffix("/api2/json")
    if not _URL.fullmatch(url):
        raise PveError(
            "schijfbeheer_url",
            "Geef het adres van Proxmox met https, bv. https://192.168.1.10:8006",
            422,
        )
    return url


def target(options: dict[str, Any]) -> Target:
    """The Proxmox host from the plugin options (not yet checked: see `check`)."""
    return Target(
        url=str(options.get("url") or "").strip().rstrip("/"),
        token_id=str(options.get("token_id") or "").strip(),
        secret=str(options.get("token_secret") or "").strip(),
        fingerprint=str(options.get("fingerprint") or "").strip(),
    )


def check(t: Target) -> Target:
    """The target with a clean address and fingerprint, or PveError."""
    if not t.ready:
        raise PveError(
            "schijfbeheer_not_configured",
            "Vul eerst het adres van Proxmox, de token-ID en het token-geheim in "
            "(Beheer → Plugins → Schijfbeheer)",
            409,
        )
    if not TOKEN_ID.fullmatch(t.token_id):
        raise PveError(
            "schijfbeheer_token_id",
            "De token-ID ziet eruit als gebruiker@realm!naam, bv. media@pve!schijfbeheer",
            422,
        )
    return Target(clean_url(t.url), t.token_id, t.secret, normalize_fingerprint(t.fingerprint))


# --- TLS ------------------------------------------------------------------------------------


def _host_port(url: str) -> tuple[str, int]:
    parts = urlsplit(url)
    return parts.hostname or "", parts.port or 443


async def peer_certificate(url: str) -> bytes:
    """The certificate the server shows (DER), fetched without checking and without sending
    anything but the TLS handshake."""
    host, port = _host_port(url)
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, ssl=ctx, server_hostname=host), TIMEOUT
        )
    except (OSError, TimeoutError) as e:
        raise _unreachable(e) from None
    try:
        obj = writer.get_extra_info("ssl_object")
        der = obj.getpeercert(binary_form=True) if obj is not None else None
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except (OSError, ssl.SSLError):
            pass
    if not der:
        raise PveError("schijfbeheer_bad_response", "Proxmox gaf geen certificaat")
    return der


def pinned_context(der: bytes) -> ssl.SSLContext:
    """A TLS context that trusts exactly this certificate (and nothing else)."""
    ctx = ssl.create_default_context(cadata=der)
    ctx.check_hostname = False
    # The pinned certificate itself is the trust anchor, also when it is not a CA
    ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return ctx


async def _verify(t: Target) -> ssl.SSLContext | bool:
    if _transport is not None:  # tests with a mock transport: no network
        return True
    if not t.fingerprint:
        return True
    der = await peer_certificate(t.url)
    seen = hashlib.sha256(der).hexdigest()
    if seen != t.fingerprint:
        raise PveError(
            "schijfbeheer_fingerprint",
            "Proxmox toont een ander certificaat dan de ingestelde vingerafdruk "
            "(vernieuwd certificaat, of een ander toestel?)",
            seen=show_fingerprint(seen),
        )
    return pinned_context(der)


async def _seen(t: Target) -> str:
    try:
        return show_fingerprint(hashlib.sha256(await peer_certificate(t.url)).hexdigest())
    except PveError:
        return ""


# --- requests -------------------------------------------------------------------------------


def _unreachable(e: BaseException) -> PveError:
    if isinstance(e, (httpx.TimeoutException, TimeoutError)):
        return PveError("schijfbeheer_unreachable", "Proxmox antwoordt niet (time-out)", 504)
    return PveError("schijfbeheer_unreachable", "Proxmox is niet bereikbaar")


class Session:
    """One connection to Proxmox for a series of GETs."""

    def __init__(self, t: Target) -> None:
        self.t = t
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> Session:
        verify = await _verify(self.t)
        self._client = httpx.AsyncClient(
            base_url=f"{self.t.url}/api2/json",
            timeout=TIMEOUT,
            verify=verify,
            transport=_transport,
            follow_redirects=False,
            headers={
                "User-Agent": AGENT,
                "Authorization": f"PVEAPIToken={self.t.token_id}={self.t.secret}",
            },
        )
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._client is not None:
            await self._client.aclose()

    async def get(self, path: str, **params: Any) -> Any:
        assert self._client is not None
        try:
            r = await self._client.get(path, params=params or None)
        except httpx.ConnectError as e:
            if "CERTIFICATE_VERIFY_FAILED" in str(e) or isinstance(e.__cause__, ssl.SSLError):
                raise PveError(
                    "schijfbeheer_tls",
                    "Het certificaat van Proxmox is niet te controleren: vul de vingerafdruk "
                    "in (Beheer → Plugins → Schijfbeheer)",
                    seen=await _seen(self.t),
                ) from None
            raise _unreachable(e) from None
        except httpx.HTTPError as e:
            raise _unreachable(e) from None
        return _data(r)


def _data(r: httpx.Response) -> Any:
    if r.status_code == 401:
        raise PveError("schijfbeheer_auth", "Proxmox weigert de token-ID of het token-geheim")
    if r.status_code == 403:
        message = _message(r)
        m = _FORBIDDEN.search(message)
        if m:
            raise PveError(
                "schijfbeheer_forbidden",
                f"De token mag dit niet: geef het recht {m.group(2)} op {m.group(1)}",
                path=m.group(1),
                privilege=m.group(2),
            )
        raise PveError(
            "schijfbeheer_forbidden_any", "De token mag dit niet: geef de rol uit de handleiding"
        )
    if r.status_code != 200:
        raise PveError(
            "schijfbeheer_status",
            f"Proxmox gaf fout {r.status_code}",
            status_code=r.status_code,
        )
    try:
        body = r.json()
    except ValueError:
        raise PveError("schijfbeheer_bad_response", "Proxmox gaf een onverwacht antwoord") from None
    if not isinstance(body, dict) or "data" not in body:
        raise PveError("schijfbeheer_bad_response", "Proxmox gaf een onverwacht antwoord")
    return body["data"]


def _message(r: httpx.Response) -> str:
    try:
        body = r.json()
    except ValueError:
        return r.reason_phrase or ""
    if isinstance(body, dict):
        return str(body.get("message") or r.reason_phrase or "")[:500]
    return ""


# --- shaping what Proxmox returns ----------------------------------------------------------


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _str(value: Any, limit: int = 200) -> str:
    return str(value).strip()[:limit] if value is not None else ""


def size_bytes(text: str) -> int | None:
    """ "500G" as Proxmox writes a size (K/M/G/T, powers of 1024; no unit = bytes)."""
    m = _SIZE.fullmatch((text or "").strip().upper())
    if not m:
        return None
    return int(float(m.group(1)) * _UNITS[m.group(2)])


def disk(d: dict[str, Any]) -> dict[str, Any]:
    used = _str(d.get("used"), 60)
    wear = d.get("wearout")
    return {
        "devpath": _str(d.get("devpath"), 120),
        "model": _str(d.get("model")),
        "vendor": _str(d.get("vendor")),
        "serial": _str(d.get("serial")),
        "wwn": _str(d.get("wwn"), 60),
        "by_id": _str(d.get("by_id_link"), 200),
        "size": _int(d.get("size")),
        "type": _str(d.get("type"), 20) or "unknown",
        "rpm": _int(d.get("rpm")),
        "health": _str(d.get("health"), 40) or "UNKNOWN",
        # Proxmox's `wearout` is the life left in percent (100 = new; the Proxmox web UI shows
        # 100 minus this as "Wearout"); N/A for an HDD
        "life_left": _int(wear) if isinstance(wear, (int, float, str)) else None,
        "used": used,
        "gpt": bool(d.get("gpt")),
        # Nothing on it (no partitions, no pool, not mounted): a candidate for a new pool
        "free": not used,
    }


def pool(p: dict[str, Any]) -> dict[str, Any]:
    size, alloc = _int(p.get("size")), _int(p.get("alloc"))
    return {
        "name": _str(p.get("name"), 120),
        "size": size,
        "alloc": alloc,
        "free": _int(p.get("free")),
        "frag": _int(p.get("frag")),
        "dedup": _float(p.get("dedup")),
        "health": _str(p.get("health"), 20) or "UNKNOWN",
    }


def storage(s: dict[str, Any]) -> dict[str, Any]:
    return {
        "storage": _str(s.get("storage"), 120),
        "type": _str(s.get("type"), 40),
        "content": sorted(c for c in _str(s.get("content"), 200).split(",") if c),
        "active": bool(s.get("active")),
        "enabled": bool(s.get("enabled", 1)),
        "shared": bool(s.get("shared")),
        "total": _int(s.get("total")),
        "used": _int(s.get("used")),
        "avail": _int(s.get("avail")),
    }


def mountpoint(key: str, value: str) -> dict[str, Any]:
    """`rootfs` or `mpN` from a container config: "local-zfs:subvol-101-disk-1,mp=/data,
    size=8G,backup=1" (a volume on a storage) or "/tank/media,mp=/media" (a bind mount)."""
    first, *rest = str(value).split(",")
    opts: dict[str, str] = {}
    for part in rest:
        k, _, v = part.partition("=")
        opts[k.strip()] = v.strip()
    bind = first.startswith("/")
    size = opts.get("size", "")
    return {
        "key": key,
        "volume": first[:300],
        "storage": "" if bind else first.partition(":")[0][:120],
        "bind": bind,
        "path": "/" if key == "rootfs" else opts.get("mp", "")[:300],
        "size": size[:20],
        "size_bytes": size_bytes(size) if size else None,
        # The root disk is always in a backup; a mount point only with backup=1
        "backup": key == "rootfs" or opts.get("backup") == "1",
        "readonly": opts.get("ro") == "1",
    }


def container(vmid: int, summary: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    mounts = [mountpoint("rootfs", config["rootfs"])] if config.get("rootfs") else []
    keys = sorted((k for k in config if re.fullmatch(r"mp\d{1,3}", k)), key=lambda k: int(k[2:]))
    mounts += [mountpoint(k, config[k]) for k in keys]
    return {
        "vmid": vmid,
        "name": _str(config.get("hostname") or summary.get("name"), 120),
        "status": _str(summary.get("status"), 20),
        "unprivileged": bool(_int(config.get("unprivileged"))),
        "mounts": mounts,
    }


# --- the overview ---------------------------------------------------------------------------


def _err(e: PveError) -> dict[str, Any]:
    return {"code": e.code, "message": e.message, "params": e.params}


async def _part(errors: dict[str, Any], name: str, coro: Any, default: Any) -> Any:
    try:
        return await coro
    except PveError as e:
        errors[name] = _err(e)
        return default


async def _containers(s: Session, node: str) -> list[dict[str, Any]]:
    rows = await s.get(f"/nodes/{node}/lxc")
    rows = [r for r in rows if isinstance(r, dict) and _int(r.get("vmid")) is not None]
    gate = asyncio.Semaphore(CONFIG_CONCURRENCY)

    async def one(r: dict[str, Any]) -> dict[str, Any]:
        vmid = int(r["vmid"])
        async with gate:
            config = await s.get(f"/nodes/{node}/lxc/{vmid}/config")
        return container(vmid, r, config if isinstance(config, dict) else {})

    out = await asyncio.gather(*(one(r) for r in rows))
    return sorted(out, key=lambda c: c["vmid"])


async def _list(s: Session, path: str, shape: Any, **params: Any) -> list[dict[str, Any]]:
    rows = await s.get(path, **params)
    return [shape(r) for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


async def node_overview(s: Session, node: str) -> dict[str, Any]:
    errors: dict[str, Any] = {}
    disks, pools, storages, cts = await asyncio.gather(
        _part(errors, "disks", _list(s, f"/nodes/{node}/disks/list", disk), []),
        _part(errors, "pools", _list(s, f"/nodes/{node}/disks/zfs", pool), []),
        _part(errors, "storages", _list(s, f"/nodes/{node}/storage", storage), []),
        _part(errors, "containers", _containers(s, node), []),
    )
    return {
        "node": node,
        "online": True,
        "disks": sorted(disks, key=lambda d: d["devpath"]),
        "pools": sorted(pools, key=lambda p: p["name"]),
        "storages": sorted(storages, key=lambda x: x["storage"]),
        "containers": cts,
        "errors": errors,
    }


async def version(s: Session) -> str:
    data = await s.get("/version")
    return _str(data.get("version"), 40) if isinstance(data, dict) else ""


async def nodes(s: Session) -> list[dict[str, Any]]:
    data = await s.get("/nodes")
    out = []
    for n in data if isinstance(data, list) else []:
        name = _str(n.get("node"), 63) if isinstance(n, dict) else ""
        if NODE.fullmatch(name):
            out.append({"node": name, "online": n.get("status") == "online"})
    return sorted(out, key=lambda n: n["node"])


async def test(t: Target) -> dict[str, Any]:
    """Connect and read the version and the nodes (what the connection test shows)."""
    t = check(t)
    async with Session(t) as s:
        v = await version(s)
        ns = await nodes(s)
    return {"version": v, "nodes": ns}


_cache: dict[Target, tuple[float, dict[str, Any]]] = {}


def forget() -> None:
    _cache.clear()


async def overview(t: Target, *, fresh: bool = False) -> dict[str, Any]:
    """Everything phase A shows, per node. A node that is offline gets only its name; a part
    the token may not read gets an error, the rest still shows."""
    t = check(t)
    now = time.monotonic()
    hit = _cache.get(t)
    if hit and not fresh and now - hit[0] < CACHE_S:
        return hit[1]
    async with Session(t) as s:
        v = await version(s)
        ns = await nodes(s)
        parts = await asyncio.gather(
            *(node_overview(s, n["node"]) if n["online"] else _offline(n["node"]) for n in ns)
        )
    result = {"version": v, "nodes": list(parts), "checked_at": time.time()}
    _cache.clear()
    _cache[t] = (now, result)
    return result


async def _offline(node: str) -> dict[str, Any]:
    return {
        "node": node,
        "online": False,
        "disks": [],
        "pools": [],
        "storages": [],
        "containers": [],
        "errors": {},
    }
