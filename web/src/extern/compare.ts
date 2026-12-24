// What to do with the differences between a server and Files (POST /extern/{id}/compare).

import type { QueueItem } from "./transfers";

export interface Difference {
  path: string;
  is_dir: boolean;
  state: "server" | "files" | "different" | "kind";
  newer: "server" | "files" | null;
  server: { size: number; mtime: string | null } | null;
  files: { size: number; mtime: string } | null;
  /** The folder on the server and in Files where it is or belongs. */
  remote_dir: string;
  folder_id: string;
  node_id: string | null;
}

/** Can this go in that direction? Something has to be there to copy. */
export function possible(d: Difference, direction: "up" | "down"): boolean {
  if (d.state === "kind") return false;
  return direction === "down" ? d.server !== null : d.node_id !== null;
}

/** Is the destination missing it, or older? */
export function outdated(d: Difference, direction: "up" | "down"): boolean {
  const source = direction === "down" ? "server" : "files";
  return d.state === source || (d.state === "different" && d.newer === source);
}

export function itemsFor(list: Difference[], direction: "up" | "down"): QueueItem[] {
  return list.map((d) => {
    const name = d.path.slice(d.path.lastIndexOf("/") + 1);
    return direction === "down"
      ? { path: `${d.remote_dir === "/" ? "" : d.remote_dir}/${name}`, folder_id: d.folder_id }
      : { path: d.remote_dir, node_id: d.node_id as string };
  });
}
