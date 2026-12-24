"""Client for the ZFS actions API of ClusterForge (plugin schijfbeheer, phase C;
docs/disk-management.md).

The platform runs in an unprivileged container and cannot run zpool or zfs. What the Proxmox API
lacks (scrubs, snapshots, growing a pool, log/cache/special devices, datasets, the ARC limit),
ClusterForge does through its agent on the host, from a fixed list of actions:

- GET  /api/v1/zfs/hosts                  the Proxmox hosts with an agent
- GET  /api/v1/zfs/hosts/{node}           pools with devices, datasets, snapshots, ARC
- POST /api/v1/zfs/hosts/{node}/actions   {action, params, dry_run}

Authentication: an API token of ClusterForge (cfa_…) with only the scope "zfs". http is allowed
(ClusterForge often listens on the LAN without TLS); with https and a fingerprint, the token only
goes to a server with exactly that certificate (as for Proxmox).
"""

from __future__ import annotations

import hashlib
import re
import ssl
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from app.schijfbeheer import proxmox
from app.schijfbeheer.proxmox import PveError

TIMEOUT = 30.0
# A run waits for the agent on the host (a scrub returns at once; adding a vdev can take a while)
RUN_TIMEOUT = 330.0
_transport: httpx.AsyncBaseTransport | None = None  # tests

_URL = re.compile(r"^https?://[A-Za-z0-9.\-\[\]:]{1,253}$")
TOKEN = re.compile(r"^cfa_[a-z0-9]{20,80}$")
NODE = proxmox.NODE

ACTIONS = (
    "scrub_start",
    "scrub_stop",
    "snapshot_create",
    "snapshot_destroy",
    "pool_add",
    "pool_attach",
    "pool_replace",
    "pool_expand",
    "pool_add_log",
    "pool_add_cache",
    "pool_add_special",
    "pool_remove",
    "pool_set",
    "dataset_create",
    "dataset_set",
    "arc_max",
    # Phase D: moving off TrueNAS
    "pool_import",
    "ct_bind_mount",
)


@dataclass(frozen=True)
class CfTarget:
    url: str
    token: str
    fingerprint: str

    @property
    def ready(self) -> bool:
        return bool(self.url and self.token)


def target(options: dict[str, Any]) -> CfTarget:
    return CfTarget(
        url=str(options.get("cf_url") or "").strip().rstrip("/"),
        token=str(options.get("cf_token") or "").strip(),
        fingerprint=str(options.get("cf_fingerprint") or "").strip(),
    )


def check(t: CfTarget) -> CfTarget:
    if not t.ready:
        raise PveError(
            "schijfbeheer_cf_not_configured",
            "Vul eerst het adres en het API-token van ClusterForge in (Beheer → Plugins → "
            "Schijfbeheer)",
            409,
        )
    url = t.url.removesuffix("/api/v1")
    if not _URL.fullmatch(url):
        raise PveError(
            "schijfbeheer_cf_url",
            "Geef het adres van ClusterForge, bv. http://192.168.1.20:8080",
            422,
        )
    if not TOKEN.fullmatch(t.token):
        raise PveError(
            "schijfbeheer_cf_token",
            "Het API-token van ClusterForge begint met cfa_ (doel: ZFS-handelingen)",
            422,
        )
    fp = proxmox.normalize_fingerprint(t.fingerprint) if url.startswith("https://") else ""
    return CfTarget(url, t.token, fp)


async def _verify(t: CfTarget) -> ssl.SSLContext | bool:
    if _transport is not None or not t.url.startswith("https://") or not t.fingerprint:
        return True
    der = await proxmox.peer_certificate(t.url)
    seen = hashlib.sha256(der).hexdigest()
    if seen != t.fingerprint:
        raise PveError(
            "schijfbeheer_cf_fingerprint",
            "ClusterForge toont een ander certificaat dan de ingestelde vingerafdruk",
            seen=proxmox.show_fingerprint(seen),
        )
    return proxmox.pinned_context(der)


def _error(r: httpx.Response) -> PveError:
    try:
        body = r.json()
    except ValueError:
        body = {}
    body = body if isinstance(body, dict) else {}
    code = str(body.get("code") or "")[:60]
    message = str(body.get("message") or "")[:500]
    if r.status_code == 401:
        return PveError("schijfbeheer_cf_auth", "ClusterForge weigert het API-token")
    if r.status_code == 403:
        return PveError(
            "schijfbeheer_cf_scope",
            "Het API-token van ClusterForge mist de scope zfs (doel: ZFS-handelingen)",
        )
    if r.status_code == 404 and code == "zfs_no_host":
        return PveError(
            "schijfbeheer_cf_no_host", "ClusterForge kent geen agent op deze Proxmox-node", 404
        )
    if r.status_code == 404:
        return PveError(
            "schijfbeheer_cf_off",
            "De ZFS-handelingen zijn er niet in ClusterForge: zet de plugin ZFS aan (en werk "
            "ClusterForge bij)",
            404,
        )
    if r.status_code == 409:
        return PveError(
            "schijfbeheer_cf_host",
            f"ClusterForge kan nu niets op de host: {message}",
            409,
            detail=message,
        )
    if r.status_code == 422:
        return PveError(
            "schijfbeheer_cf_refused",
            f"ClusterForge weigert: {message}",
            422,
            detail=message,
            reason=code.removeprefix("zfs_"),
        )
    if r.status_code == 502 and code == "zfs_failed":
        output = body.get("output") if isinstance(body.get("output"), list) else []
        last = " | ".join(str(x)[:200] for x in output[-5:])
        return PveError(
            "schijfbeheer_cf_failed",
            f"Het commando mislukte op de host: {message}",
            detail=(message + (": " + last if last else ""))[:600],
        )
    return PveError(
        "schijfbeheer_cf_status",
        f"ClusterForge gaf fout {r.status_code}",
        status_code=r.status_code,
    )


async def _request(
    t: CfTarget,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    wait_s: float = TIMEOUT,
) -> Any:
    t = check(t)
    verify = await _verify(t)
    async with httpx.AsyncClient(
        base_url=f"{t.url}/api/v1",
        timeout=wait_s,
        verify=verify,
        transport=_transport,
        follow_redirects=False,
        headers={"User-Agent": proxmox.AGENT, "Authorization": f"Bearer {t.token}"},
    ) as client:
        try:
            r = await client.request(method, path, json=body)
        except httpx.ConnectError as e:
            if "CERTIFICATE_VERIFY_FAILED" in str(e) or isinstance(e.__cause__, ssl.SSLError):
                raise PveError(
                    "schijfbeheer_cf_tls",
                    "Het certificaat van ClusterForge is niet te controleren: vul de "
                    "vingerafdruk in, of gebruik http op het LAN",
                ) from None
            raise PveError(
                "schijfbeheer_cf_unreachable", "ClusterForge is niet bereikbaar"
            ) from None
        except httpx.TimeoutException:
            raise PveError(
                "schijfbeheer_cf_unreachable", "ClusterForge antwoordt niet (time-out)", 504
            ) from None
        except httpx.HTTPError:
            raise PveError(
                "schijfbeheer_cf_unreachable", "ClusterForge is niet bereikbaar"
            ) from None
    if r.status_code != 200:
        raise _error(r)
    try:
        data = r.json()
    except ValueError:
        raise PveError(
            "schijfbeheer_cf_bad_response", "ClusterForge gaf een onverwacht antwoord"
        ) from None
    if not isinstance(data, dict):
        raise PveError("schijfbeheer_cf_bad_response", "ClusterForge gaf een onverwacht antwoord")
    return data


def _node(node: str) -> str:
    if not NODE.fullmatch(node or ""):
        raise PveError("schijfbeheer_not_found", "Onbekende node, pool of schijf", 404)
    return quote(node, safe="")


async def hosts(t: CfTarget) -> list[dict[str, Any]]:
    data = await _request(t, "GET", "/zfs/hosts")
    out = []
    for h in data.get("hosts") or []:
        if isinstance(h, dict) and NODE.fullmatch(str(h.get("node") or "")):
            out.append(
                {
                    "node": str(h["node"]),
                    "online": bool(h.get("online")),
                    "problem": str(h.get("problem") or "")[:300],
                }
            )
    return out


async def state(t: CfTarget, node: str) -> dict[str, Any]:
    return await _request(t, "GET", f"/zfs/hosts/{_node(node)}", wait_s=90.0)


async def action(
    t: CfTarget, node: str, name: str, params: dict[str, Any], dry_run: bool
) -> dict[str, Any]:
    if name not in ACTIONS:
        raise PveError(
            "schijfbeheer_cf_refused",
            "ClusterForge weigert: unknown action",
            422,
            detail="unknown action",
            reason="action",
        )
    return await _request(
        t,
        "POST",
        f"/zfs/hosts/{_node(node)}/actions",
        {"action": name, "params": params, "dry_run": dry_run},
        wait_s=90.0 if dry_run else RUN_TIMEOUT,
    )
