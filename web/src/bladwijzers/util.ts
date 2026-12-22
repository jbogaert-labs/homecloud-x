// Helpers of the bookmarks page (plugin bladwijzers), without React so they can be tested.

import type { MessageKey } from "../i18n";

export const API = "/api/v1/bladwijzers";
export const MAX_IMPORT = 30_000_000;

export interface Block {
  k: "h" | "p" | "li" | "quote" | "pre";
  t: string;
}
export interface Bookmark {
  id: string;
  url: string;
  title: string;
  note: string;
  tags: string[];
  folder_id: string | null;
  pinned: boolean;
  saved_at: string | null;
  checked_at: string | null;
  error: string | null;
  created_at: string;
  can_edit: boolean;
  blocks?: Block[];
}
export interface Folder {
  id: string;
  parent_id: string | null;
  name: string;
  color: string;
  count: number;
  own: boolean;
  owner: string | null;
  can_edit: boolean;
  shared: boolean;
  public: boolean;
}
export interface Overview {
  folders: Folder[];
  tags: { name: string; count: number }[];
  total: number;
  unsorted: number;
  pinned: number;
  broken: number;
}

/** What the list shows: everything, one of the fixed views, a folder or a tag. */
export type View = { kind: "all" | "pinned" | "broken" | "unsorted" } | { kind: "folder" | "tag"; id: string };

export function listQuery(view: View, q: string, sort: string, offset: number): string {
  const p = new URLSearchParams();
  if (q.trim()) p.set("q", q.trim());
  if (view.kind === "folder") p.set("folder", view.id);
  else if (view.kind === "tag") p.set("tag", view.id);
  else if (view.kind === "unsorted") p.set("folder", "none");
  else if (view.kind !== "all") p.set("show", view.kind);
  if (sort !== "new") p.set("sort", sort);
  if (offset) p.set("offset", String(offset));
  return p.toString();
}

/** The folders as a tree in one list, each with its depth. */
export function tree(folders: readonly Folder[]): { folder: Folder; depth: number }[] {
  const children = new Map<string | null, Folder[]>();
  for (const f of folders) {
    const have = children.get(f.parent_id);
    if (have) have.push(f);
    else children.set(f.parent_id, [f]);
  }
  const out: { folder: Folder; depth: number }[] = [];
  const add = (parent: string | null, depth: number) => {
    for (const folder of children.get(parent) ?? []) {
      out.push({ folder, depth });
      add(folder.id, depth + 1);
    }
  };
  add(null, 0);
  return out;
}

/** The folder itself and everything below it (a folder cannot move into those). */
export function withBelow(folders: readonly Folder[], id: string): Set<string> {
  const ids = new Set([id]);
  for (const { folder } of tree(folders)) if (folder.parent_id && ids.has(folder.parent_id)) ids.add(folder.id);
  return ids;
}

/** "a, b , a" → ["a", "b"] */
export function parseTags(text: string): string[] {
  const seen = new Map<string, string>();
  for (const part of text.split(",")) {
    const tag = part.trim();
    if (tag && !seen.has(tag.toLowerCase())) seen.set(tag.toLowerCase(), tag);
  }
  return [...seen.values()];
}

const ERRORS = ["unreachable", "private", "kind", "too_big"];

/** The text for the error code of the server ("status_404", "private", …). */
export function errorKey(code: string): MessageKey {
  if (code.startsWith("status_")) return "bladwijzers.err.status";
  return (ERRORS.includes(code) ? `bladwijzers.err.${code}` : "bladwijzers.err.unknown") as MessageKey;
}

/** The button for the bookmarks bar. The page goes in the fragment: that is never sent to a
 * server, so the address does not end up in an access log. */
export function bookmarklet(origin: string): string {
  const code = `(()=>{window.open(${JSON.stringify(`${origin}/bladwijzers`)}+"#add="+encodeURIComponent(JSON.stringify([location.href,document.title])),"_blank")})();`;
  return `javascript:${encodeURIComponent(code)}`;
}

/** The page the button sent along, from the fragment. */
export function fromHash(hash: string): { url: string; title: string } | null {
  if (!hash.startsWith("#add=")) return null;
  try {
    const data: unknown = JSON.parse(decodeURIComponent(hash.slice(5)));
    if (!Array.isArray(data) || typeof data[0] !== "string" || !/^https?:\/\//i.test(data[0])) return null;
    return { url: data[0], title: typeof data[1] === "string" ? data[1].slice(0, 300) : "" };
  } catch {
    return null;
  }
}
