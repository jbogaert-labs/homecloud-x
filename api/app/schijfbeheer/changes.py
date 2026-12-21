"""Changes through the Proxmox API (plugin schijfbeheer, phase B; docs/disk-management.md).

Three changes, each in two steps:

1. **Plan** (`plan_mount`, `plan_grow`, `plan_pool`): checked against a fresh overview of the
   node, nothing changes. The answer holds the exact command (as you would type it on the host),
   what can't be undone, what the admin must type to confirm, and a signed plan (HMAC with the
   app secret, valid PLAN_TTL_S) that holds the API call itself.
2. **Apply** (`apply`): only with the plugin option "allow writes" on, the admin's password, and
   the confirmation typed exactly (the CT number; for a new pool the serial number of every
   disk). The plan is checked again against a fresh overview (a disk that got used meanwhile
   stops it), then the API call runs and, for a task, the platform waits for its end.

- mount: a new volume on a Proxmox storage as mount point mpN of a container
  (`pct set <id> -mpN <storage>:<GiB>,mp=<path>,backup=<0|1>`)
- grow: a mount point (or the root disk) of a container grows (`pct resize <id> <key> +<n>G`);
  shrinking is not possible in Proxmox
- pool: a new ZFS pool from empty disks (`pvesh create /nodes/<node>/disks/zfs …`); only disks
  Proxmox reports as unused, and only on the same node
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from app.config import Settings
from app.schijfbeheer import proxmox
from app.schijfbeheer.proxmox import PveError

PLAN_TTL_S = 600
INFO = b"platform schijfbeheer plan v1"
MAX_GIB = 1024 * 1024  # 1 PiB, a sanity limit
PATH = re.compile(r"^/[A-Za-z0-9._/-]{1,200}$")
POOL_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,62}$")
MOUNT_KEY = re.compile(r"^(rootfs|mp\d{1,3})$")
RESERVED = {"/", "/proc", "/sys", "/dev", "/etc", "/usr", "/bin", "/sbin", "/lib", "/boot", "/run"}
RAID_MIN = {"single": 1, "mirror": 2, "raid10": 4, "raidz": 3, "raidz2": 4, "raidz3": 5}
COMPRESSION = ("lz4", "zstd", "on", "off", "gzip")


@dataclass
class Plan:
    kind: str
    node: str
    method: str
    path: str
    params: dict[str, Any]
    command: str
    # What the admin must type, one entry per field (exact text)
    confirm: list[str]
    # What the page shows next to each field
    confirm_labels: list[str]
    summary: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    # The input of the planner, to plan again before applying
    request: dict[str, Any] = field(default_factory=dict)

    def public(self, settings: Settings) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "node": self.node,
            "command": self.command,
            "confirm_labels": self.confirm_labels,
            "summary": self.summary,
            "warnings": self.warnings,
            "plan": sign(settings, self),
            "expires_in": PLAN_TTL_S,
        }


def _fail(code: str, message: str, status: int = 422, **params: Any) -> PveError:
    return PveError(code, message, status, **params)


# --- signing ---------------------------------------------------------------------------------


def _key(settings: Settings) -> bytes:
    return hmac.new(settings.secret().encode(), INFO, hashlib.sha256).digest()


def sign(settings: Settings, plan: Plan) -> str:
    return sign_body(
        settings,
        {
            "kind": plan.kind,
            "node": plan.node,
            "method": plan.method,
            "path": plan.path,
            "params": plan.params,
            "command": plan.command,
            "confirm": plan.confirm,
            "request": plan.request,
        },
    )


def sign_body(settings: Settings, body: dict[str, Any]) -> str:
    """A signed, expiring token for `body` (also used for the ZFS actions, zfs.py)."""
    body = {**body, "exp": int(time.time()) + PLAN_TTL_S}
    raw = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    mac = hmac.new(_key(settings), raw, hashlib.sha256).digest()
    return (
        base64.urlsafe_b64encode(raw).decode().rstrip("=")
        + "."
        + base64.urlsafe_b64encode(mac).decode().rstrip("=")
    )


def _b64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def unsign(settings: Settings, token: str) -> dict[str, Any]:
    """The signed plan, or PveError when it was changed or is too old."""
    try:
        raw_b64, mac_b64 = token.split(".", 1)
        raw, mac = _b64(raw_b64), _b64(mac_b64)
    except (ValueError, TypeError):
        raise _fail(
            "schijfbeheer_plan_invalid", "Dit plan is niet geldig: maak een nieuw"
        ) from None
    want = hmac.new(_key(settings), raw, hashlib.sha256).digest()
    if not hmac.compare_digest(mac, want):
        raise _fail("schijfbeheer_plan_invalid", "Dit plan is niet geldig: maak een nieuw")
    body = json.loads(raw)
    if int(body.get("exp", 0)) < time.time():
        raise _fail("schijfbeheer_plan_expired", "Dit plan is verlopen: maak een nieuw", 409)
    return body


# --- planning --------------------------------------------------------------------------------


def _node(overview: dict[str, Any], node: str) -> dict[str, Any]:
    for n in overview.get("nodes", []):
        if n["node"] == node:
            if not n["online"]:
                raise _fail("schijfbeheer_node_offline", f"Node {node} is offline", 409, node=node)
            return n
    raise _fail("schijfbeheer_not_found", "Onbekende node, pool of schijf", 404)


def _container(n: dict[str, Any], vmid: int) -> dict[str, Any]:
    for c in n["containers"]:
        if c["vmid"] == vmid:
            return c
    raise _fail("schijfbeheer_ct_not_found", f"CT {vmid} staat niet op deze node", 404, vmid=vmid)


def plan_mount(
    overview: dict[str, Any],
    node: str,
    vmid: int,
    storage: str,
    size_gib: int,
    path: str,
    backup: bool,
) -> Plan:
    n = _node(overview, node)
    ct = _container(n, vmid)
    path = path.rstrip("/") or "/"
    if path == "/":
        raise _fail("schijfbeheer_path_reserved", "Dit pad is van het systeem in de CT", path=path)
    if not PATH.fullmatch(path) or ".." in path.split("/") or "//" in path:
        raise _fail("schijfbeheer_path", "Geef een absoluut pad in de CT, bv. /mnt/data")
    if path in RESERVED or any(path.startswith(r + "/") for r in RESERVED if r != "/"):
        raise _fail("schijfbeheer_path_reserved", "Dit pad is van het systeem in de CT", path=path)
    if any(m["path"] == path for m in ct["mounts"]):
        raise _fail("schijfbeheer_path_used", "Op dit pad staat al een mount point", path=path)
    st = next((s for s in n["storages"] if s["storage"] == storage), None)
    if st is None or not st["active"] or "rootdir" not in st["content"]:
        raise _fail(
            "schijfbeheer_storage",
            "Kies een actieve opslag die containerschijven mag bevatten (inhoud rootdir)",
            storage=storage,
        )
    if not 1 <= size_gib <= MAX_GIB:
        raise _fail("schijfbeheer_size", "Geef een grootte in GiB (minstens 1)")
    if st["avail"] is not None and size_gib * 1024**3 > st["avail"]:
        raise _fail(
            "schijfbeheer_no_space",
            "Er is niet genoeg vrije ruimte op deze opslag",
            storage=storage,
        )
    used = {m["key"] for m in ct["mounts"]}
    key = next((f"mp{i}" for i in range(256) if f"mp{i}" not in used), None)
    if key is None:
        raise _fail("schijfbeheer_no_slot", "Deze CT heeft al 256 mount points")
    value = f"{storage}:{size_gib},mp={path},backup={1 if backup else 0}"
    warnings = ["mount_restart"] if ct["status"] == "running" else []
    if ct["unprivileged"]:
        warnings.append("mount_owner")
    return Plan(
        kind="mount",
        node=node,
        method="PUT",
        path=f"/nodes/{node}/lxc/{vmid}/config",
        params={key: value},
        command=f"pct set {vmid} -{key} {value}",
        confirm=[str(vmid)],
        confirm_labels=[f"CT {vmid}"],
        summary={
            "vmid": vmid,
            "name": ct["name"],
            "key": key,
            "storage": storage,
            "size_gib": size_gib,
            "path": path,
            "backup": backup,
        },
        warnings=warnings,
        request={
            "kind": "mount",
            "node": node,
            "vmid": vmid,
            "storage": storage,
            "size_gib": size_gib,
            "path": path,
            "backup": backup,
        },
    )


def plan_grow(overview: dict[str, Any], node: str, vmid: int, key: str, add_gib: int) -> Plan:
    n = _node(overview, node)
    ct = _container(n, vmid)
    if not MOUNT_KEY.fullmatch(key):
        raise _fail("schijfbeheer_not_found", "Onbekende node, pool of schijf", 404)
    m = next((m for m in ct["mounts"] if m["key"] == key), None)
    if m is None:
        raise _fail("schijfbeheer_not_found", "Onbekende node, pool of schijf", 404)
    if m["bind"]:
        raise _fail("schijfbeheer_bind", "Een map van de host groeit niet via Proxmox")
    if not 1 <= add_gib <= MAX_GIB:
        raise _fail("schijfbeheer_size", "Geef een grootte in GiB (minstens 1)")
    st = next((s for s in n["storages"] if s["storage"] == m["storage"]), None)
    if st is not None and st["avail"] is not None and add_gib * 1024**3 > st["avail"]:
        raise _fail(
            "schijfbeheer_no_space",
            "Er is niet genoeg vrije ruimte op deze opslag",
            storage=m["storage"],
        )
    return Plan(
        kind="grow",
        node=node,
        method="PUT",
        path=f"/nodes/{node}/lxc/{vmid}/resize",
        params={"disk": key, "size": f"+{add_gib}G"},
        command=f"pct resize {vmid} {key} +{add_gib}G",
        confirm=[str(vmid)],
        confirm_labels=[f"CT {vmid}"],
        summary={
            "vmid": vmid,
            "name": ct["name"],
            "key": key,
            "path": m["path"],
            "from": m["size"],
            "add_gib": add_gib,
        },
        warnings=["grow_only"],
        request={"kind": "grow", "node": node, "vmid": vmid, "key": key, "add_gib": add_gib},
    )


def plan_pool(
    overview: dict[str, Any],
    node: str,
    name: str,
    devices: list[str],
    raidlevel: str,
    ashift: int,
    compression: str,
    add_storage: bool,
) -> Plan:
    n = _node(overview, node)
    if not POOL_NAME.fullmatch(name) or name in ("mirror", "raidz", "spare", "log", "cache"):
        raise _fail(
            "schijfbeheer_pool_name", "Een poolnaam begint met een letter (a-z, 0-9, _ . : -)"
        )
    if any(p["name"] == name for p in n["pools"]) or any(
        s["storage"] == name for s in n["storages"]
    ):
        raise _fail(
            "schijfbeheer_pool_exists", "Er is al een pool of opslag met die naam", name=name
        )
    if raidlevel not in RAID_MIN:
        raise _fail("schijfbeheer_raid", "Kies single, mirror, raid10, raidz, raidz2 of raidz3")
    if not 9 <= ashift <= 16:
        raise _fail(
            "schijfbeheer_ashift", "ashift ligt tussen 9 en 16 (12 voor de meeste schijven)"
        )
    if compression not in COMPRESSION:
        raise _fail("schijfbeheer_compression", "Kies lz4, zstd, on, off of gzip")
    if len(set(devices)) != len(devices) or not devices:
        raise _fail("schijfbeheer_devices", "Kies elke schijf één keer")
    by_path = {d["devpath"]: d for d in n["disks"]}
    chosen = []
    for dev in devices:
        d = by_path.get(dev)
        if d is None:
            raise _fail("schijfbeheer_not_found", "Onbekende node, pool of schijf", 404)
        if not d["free"]:
            raise _fail(
                "schijfbeheer_disk_in_use",
                f"Schijf {dev} is in gebruik ({d['used']}): alleen lege schijven",
                409,
                disk=dev,
                used=d["used"],
            )
        chosen.append(d)
    want = RAID_MIN[raidlevel]
    if len(chosen) < want or (raidlevel == "raid10" and len(chosen) % 2):
        raise _fail(
            "schijfbeheer_raid_disks",
            f"{raidlevel} vraagt minstens {want} schijven"
            + (" (een even aantal)" if raidlevel == "raid10" else ""),
            raidlevel=raidlevel,
            count=want,
        )
    if raidlevel == "single" and len(chosen) != 1:
        raise _fail("schijfbeheer_raid_disks", "single is één schijf", raidlevel="single", count=1)
    sizes = {d["size"] for d in chosen if d["size"]}
    warnings = ["pool_wipe"]
    if raidlevel == "single":
        warnings.append("pool_single")
    if len(sizes) > 1:
        warnings.append("pool_sizes")
    if any(d["health"] not in ("PASSED", "OK", None, "UNKNOWN") for d in chosen):
        warnings.append("pool_bad_disk")
    params = {
        "name": name,
        "devices": ",".join(devices),
        "raidlevel": raidlevel,
        "ashift": ashift,
        "compression": compression,
        "add_storage": 1 if add_storage else 0,
    }
    command = (
        f"pvesh create /nodes/{node}/disks/zfs --name {name} --raidlevel {raidlevel} "
        f"--devices {params['devices']} --ashift {ashift} --compression {compression} "
        f"--add_storage {params['add_storage']}"
    )
    return Plan(
        kind="pool",
        node=node,
        method="POST",
        path=f"/nodes/{node}/disks/zfs",
        params=params,
        command=command,
        confirm=[d["serial"] or d["devpath"] for d in chosen],
        confirm_labels=[
            f"{d['devpath']} ({d['model'] or '?'})" + ("" if d["serial"] else " — devpath")
            for d in chosen
        ],
        summary={
            "name": name,
            "raidlevel": raidlevel,
            "devices": [
                {
                    "devpath": d["devpath"],
                    "model": d["model"],
                    "serial": d["serial"],
                    "size": d["size"],
                }
                for d in chosen
            ],
            "ashift": ashift,
            "compression": compression,
            "add_storage": add_storage,
        },
        warnings=warnings,
        request={
            "kind": "pool",
            "node": node,
            "name": name,
            "devices": devices,
            "raidlevel": raidlevel,
            "ashift": ashift,
            "compression": compression,
            "add_storage": add_storage,
        },
    )


def replan(overview: dict[str, Any], request: dict[str, Any]) -> Plan:
    """The same planner with the same input, on a fresh overview."""
    r = dict(request)
    kind = r.pop("kind")
    if kind == "mount":
        return plan_mount(overview, **r)
    if kind == "grow":
        return plan_grow(overview, **r)
    if kind == "pool":
        return plan_pool(overview, **r)
    raise _fail("schijfbeheer_plan_invalid", "Dit plan is niet geldig: maak een nieuw")


def confirmed(expected: list[str], typed: list[str]) -> bool:
    """Every field typed exactly (spaces around it don't count; serials are case-insensitive)."""
    if len(expected) != len(typed):
        return False
    return all(
        e.strip().casefold() == t.strip().casefold() for e, t in zip(expected, typed, strict=True)
    )


async def apply(t: proxmox.Target, body: dict[str, Any]) -> dict[str, Any]:
    """Run a checked, confirmed plan: plan again on a fresh overview, then the API call."""
    if body.get("kind") not in ("mount", "grow", "pool") or "request" not in body:
        raise _fail("schijfbeheer_plan_invalid", "Dit plan is niet geldig: maak een nieuw")
    overview = await proxmox.overview(t, fresh=True)
    again = replan(overview, body["request"])
    if (again.method, again.path, again.params) != (body["method"], body["path"], body["params"]):
        raise _fail(
            "schijfbeheer_plan_changed",
            "Er veranderde iets op de host sinds het plan: bekijk het opnieuw",
            409,
        )
    t = proxmox.check(t)
    async with proxmox.Session(t) as s:
        result = await s.call(again.method, again.path, again.params)
        task = (
            await proxmox.wait_task(s, again.node, result)
            if isinstance(result, str)
            else {"done": True}
        )
        pending = False
        if again.kind == "mount" and task["done"]:
            rows = await s.get(f"/nodes/{again.node}/lxc/{again.summary['vmid']}/pending")
            key = again.summary["key"]
            pending = any(
                isinstance(r, dict) and r.get("key") == key and "pending" in r for r in rows or []
            )
    proxmox.forget()
    return {
        "ok": True,
        "kind": again.kind,
        "command": again.command,
        "done": task["done"],
        "upid": task.get("upid"),
        # The mount point waits for a restart of the CT (Proxmox could not add it live)
        "restart_needed": pending,
    }
