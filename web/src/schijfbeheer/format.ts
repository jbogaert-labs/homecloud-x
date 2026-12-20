// Pure helpers for Admin → Disk management (plugin schijfbeheer), without React (tested in
// schijfbeheer.test.ts): health → badge class, problem texts, the vdev tree, the setup commands.

import { type MessageKey, t } from "../i18n";

export type Tone = "ok" | "degraded" | "down";

/** SMART health as Proxmox reports it (PASSED, OK, FAILED, UNKNOWN, …). */
export function diskTone(health: string): Tone {
  const h = health.toUpperCase();
  if (h === "PASSED" || h === "OK") return "ok";
  if (h === "UNKNOWN" || h === "") return "degraded";
  return "down";
}

/** Life left of an SSD in percent: under 10 is urgent, under 30 worth watching. */
export function lifeTone(left: number | null): Tone | null {
  if (left === null) return null;
  if (left < 10) return "down";
  if (left < 30) return "degraded";
  return "ok";
}

/** The state of a ZFS pool (zpool health). */
export function poolTone(health: string): Tone {
  const h = health.toUpperCase();
  if (h === "ONLINE") return "ok";
  if (h === "DEGRADED") return "degraded";
  return "down";
}

/** Share used, 0…1, or null when the size is unknown. */
export function usedShare(used: number | null, total: number | null): number | null {
  if (used === null || total === null || total <= 0) return null;
  return Math.min(1, Math.max(0, used / total));
}

/** The commands for a Proxmox node shell: a role with only the audit privileges, a user and a
 * token that inherits them. */
export const SETUP_COMMANDS = [
  'pveum role add MediaDiskAudit -privs "Sys.Audit VM.Audit Datastore.Audit"',
  "pveum user add media@pve",
  "pveum acl modify / -user media@pve -role MediaDiskAudit",
  "pveum user token add media@pve schijfbeheer --privsep 0",
].join("\n");

const PROBLEMS = ["disk_failed", "disk_worn", "pool_state", "pool_full", "scrub_old", "node_offline"];

/** The sentence for an open problem of the hourly check, as in the notification. */
export function problemText(p: { problem: string; node: string; item: string; value: string }): string {
  const vars = { node: p.node, item: p.item, value: p.value };
  return PROBLEMS.includes(p.problem) ? t(`notify.diskHealth.${p.problem}` as MessageKey, vars) : p.problem;
}

interface Tree {
  name: string;
  children: Tree[];
}

/** A vdev tree as rows with their depth (the pool itself, then mirror-0, then its disks). */
export function flatten<T extends Tree>(nodes: T[], depth = 0, prefix = ""): { v: T; depth: number; path: string }[] {
  return nodes.flatMap((v, i) => {
    const path = `${prefix}${i}:${v.name}/`;
    return [{ v, depth, path }, ...flatten(v.children as T[], depth + 1, path)];
  });
}
