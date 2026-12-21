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

/** Phase B: the extra role for changes (Admin → Plugins → Disk management → "Allow changes").
 * VM.Config.Disk + Datastore.AllocateSpace: add or grow a mount point; Sys.Modify +
 * Datastore.Allocate: create a ZFS pool and add it as storage. */
export const WRITE_COMMANDS = [
  'pveum role add MediaDiskWrite -privs "VM.Config.Disk Datastore.AllocateSpace Datastore.Allocate Sys.Modify"',
  "pveum acl modify / -user media@pve -role MediaDiskWrite",
].join("\n");

/** The least number of disks per ZFS layout (as app/schijfbeheer/changes.py, RAID_MIN). */
export const RAID_MIN = { single: 1, mirror: 2, raid10: 4, raidz: 3, raidz2: 4, raidz3: 5 } as const;
export type RaidLevel = keyof typeof RAID_MIN;

/** Can this layout be made from `count` disks? */
export function raidFits(level: RaidLevel, count: number): boolean {
  if (level === "single") return count === 1;
  if (level === "raid10") return count >= 4 && count % 2 === 0;
  return count >= RAID_MIN[level];
}

/** The storages a new mount point can go on: active, and allowed to hold container disks. */
export function mountStorages<S extends { active: boolean; content: string[] }>(storages: S[]): S[] {
  return storages.filter((s) => s.active && s.content.includes("rootdir"));
}

/** Warnings of a plan the page knows a text for (others show as their code). */
export const WARNINGS = [
  "mount_restart",
  "mount_owner",
  "grow_only",
  "pool_wipe",
  "pool_single",
  "pool_sizes",
  "pool_bad_disk",
  // Phase C (ClusterForge, docs/zfs-actions.md there)
  "add_permanent",
  "no_redundancy",
  "layout_differs",
  "resilver",
  "replace_healthy",
  "log_single",
  "special_permanent",
  "snapshot_gone",
  "sync_disabled",
  "recordsize_new_files",
  "mountpoint_moves",
  "arc_large",
  // Phase D: moving off TrueNAS
  "import_mountpoints",
  "import_no_upgrade",
  "pool_degraded",
  "bind_uid_map",
  "bind_writable",
  "bind_restart",
] as const;

export function warningText(code: string): string {
  return (WARNINGS as readonly string[]).includes(code)
    ? t(`schijfbeheer.change.warnings.${code}` as MessageKey)
    : code;
}

/** Phase C: layouts of a vdev that joins a pool ("single" = one disk, no redundancy). */
export const LAYOUTS = ["mirror", "raidz", "raidz2", "raidz3", "single"] as const;
export type ZfsLayout = (typeof LAYOUTS)[number];
const LAYOUT_MIN: Record<ZfsLayout, number> = { mirror: 2, raidz: 3, raidz2: 4, raidz3: 5, single: 1 };

export function layoutFits(layout: ZfsLayout, count: number): boolean {
  return layout === "single" ? count === 1 : count >= LAYOUT_MIN[layout];
}

/** The path ZFS gets for a disk: by-id when Proxmox knows it (stable across reboots). */
export function diskPath(d: { devpath: string; by_id: string }): string {
  return d.by_id && d.by_id.startsWith("/dev/disk/by-id/") ? d.by_id : d.devpath;
}

/** Dataset properties the page offers, with their values (null = free text, as ClusterForge
 * checks it: none or a size like 500G). */
export const PROPS: Record<string, readonly string[] | null> = {
  compression: ["lz4", "zstd", "zstd-3", "zstd-9", "gzip", "off"],
  recordsize: ["16K", "64K", "128K", "256K", "512K", "1M"],
  atime: ["on", "off"],
  sync: ["standard", "always", "disabled"],
  quota: null,
};
