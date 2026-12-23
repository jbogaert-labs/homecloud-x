"""ZFS actions through ClusterForge (plugin schijfbeheer, phase C; docs/disk-management.md).

The same two steps as the Proxmox changes (changes.py):

1. **Plan**: ClusterForge checks the action against a fresh state of the host (dry run) and
   returns the exact command and its warnings; the platform signs the plan (10 minutes) together
   with what the admin must type: the name of the pool, dataset, snapshot or node it touches.
2. **Apply**: with "Allow changes" on, the typed name and the admin's password. The platform asks
   ClusterForge for a dry run again and stops when the command is no longer the same (something
   changed on the host), and only then runs it.

Only known parameters of each action go to ClusterForge; ClusterForge validates them again.
"""

from __future__ import annotations

from typing import Any

from app.config import Settings
from app.schijfbeheer import cf, changes
from app.schijfbeheer.proxmox import PveError

# The parameters each action takes (and their type)
PARAMS: dict[str, dict[str, type]] = {
    "scrub_start": {"pool": str},
    "scrub_stop": {"pool": str},
    "snapshot_create": {"dataset": str, "name": str, "recursive": bool},
    "snapshot_destroy": {"snapshot": str},
    "pool_add": {"pool": str, "layout": str, "devices": list},
    "pool_attach": {"pool": str, "device": str, "new_device": str},
    "pool_replace": {"pool": str, "device": str, "new_device": str},
    "pool_expand": {"pool": str, "device": str},
    "pool_add_log": {"pool": str, "devices": list},
    "pool_add_cache": {"pool": str, "devices": list},
    "pool_add_special": {"pool": str, "devices": list},
    "pool_remove": {"pool": str, "device": str},
    "pool_set": {"pool": str, "prop": str, "value": str},
    "dataset_create": {"dataset": str, "props": dict},
    "dataset_set": {"dataset": str, "props": dict},
    "arc_max": {"bytes": int},
    # Phase D: moving off TrueNAS
    "pool_import": {"pool": str, "id": str, "new_name": str},
    "ct_bind_mount": {"dataset": str, "vmid": int, "ct_path": str, "read_only": bool},
}


def _bad() -> PveError:
    return PveError(
        "schijfbeheer_cf_refused",
        "ClusterForge weigert: invalid parameters",
        422,
        detail="invalid parameters",
        reason="params",
    )


def clean(action: str, params: dict[str, Any]) -> dict[str, Any]:
    """Only the known parameters of the action, with the right type (strings at most 300
    characters, lists of strings, a dict of string to string)."""
    spec = PARAMS.get(action)
    if spec is None:
        raise PveError(
            "schijfbeheer_cf_refused",
            "ClusterForge weigert: unknown action",
            422,
            detail="unknown action",
            reason="action",
        )
    out: dict[str, Any] = {}
    for key, kind in spec.items():
        if key not in params or params[key] is None:
            continue
        v = params[key]
        if kind is bool:
            if not isinstance(v, bool):
                raise _bad()
        elif kind is int:
            if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v < 2**53:
                raise _bad()
        elif kind is str:
            if not isinstance(v, str) or len(v) > 300:
                raise _bad()
        elif kind is list:
            if (
                not isinstance(v, list)
                or len(v) > 24
                or not all(isinstance(x, str) and len(x) <= 300 for x in v)
            ):
                raise _bad()
        elif kind is dict:
            if (
                not isinstance(v, dict)
                or len(v) > 20
                or not all(
                    isinstance(k, str) and isinstance(x, str) and len(k) <= 40 and len(x) <= 300
                    for k, x in v.items()
                )
            ):
                raise _bad()
        out[key] = v
    return out


def target_of(action: str, params: dict[str, Any], node: str) -> str:
    """What the admin types to confirm: the thing the action touches."""
    if action == "arc_max":
        return node
    if action == "ct_bind_mount":
        return str(params.get("vmid") or "")
    if action == "pool_import":
        return str(params.get("new_name") or params.get("pool") or "")
    if action == "snapshot_destroy":
        return str(params.get("snapshot") or "")
    if action.startswith("dataset_") or action == "snapshot_create":
        return str(params.get("dataset") or "")
    return str(params.get("pool") or "")


async def plan(
    t: cf.CfTarget, settings: Settings, node: str, action: str, params: dict[str, Any]
) -> dict[str, Any]:
    params = clean(action, params)
    res = await cf.action(t, node, action, params, dry_run=True)
    p = res.get("plan") if isinstance(res.get("plan"), dict) else {}
    command = str(p.get("command") or "")
    confirm = target_of(action, params, node)
    token = changes.sign_body(
        settings,
        {
            "kind": "zfs",
            "node": node,
            "action": action,
            "params": params,
            "command": command,
            "confirm": [confirm],
        },
    )
    return {
        "kind": "zfs",
        "action": action,
        "node": node,
        "command": command,
        "warnings": [str(w)[:40] for w in p.get("warnings") or []],
        "devices": [str(d)[:300] for d in p.get("devices") or []],
        "undoable": bool(p.get("undoable")),
        "confirm_labels": [confirm],
        "plan": token,
        "expires_in": changes.PLAN_TTL_S,
    }


async def apply(t: cf.CfTarget, body: dict[str, Any]) -> dict[str, Any]:
    """Run a signed, confirmed plan: dry run again, same command, then the run."""
    if body.get("kind") != "zfs":
        raise PveError("schijfbeheer_plan_invalid", "Dit plan is niet geldig: maak een nieuw", 422)
    node, action, params = body["node"], body["action"], body["params"]
    again = await cf.action(t, node, action, params, dry_run=True)
    command = str((again.get("plan") or {}).get("command") or "")
    if command != body["command"]:
        raise PveError(
            "schijfbeheer_plan_changed",
            "Er veranderde iets op de host sinds het plan: bekijk het opnieuw",
            409,
        )
    res = await cf.action(t, node, action, params, dry_run=False)
    return {
        "ok": True,
        "kind": "zfs",
        "action": action,
        "command": command,
        "output": [str(x)[:300] for x in (res.get("output") or [])][-50:],
    }
