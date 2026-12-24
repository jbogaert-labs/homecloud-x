// The transfer queue of External storage (api/app/extern/transfers.py). The server does the work;
// this part sends the files of the browser in pieces and goes on after a network failure. A file
// that was half sent when the page closed continues when the same file is chosen again.

import { ApiError, api } from "../api";
import type { Collected } from "../upload/walk";

const API = "/api/v1/extern";
export const PIECE = 8 * 1024 * 1024;
/** So many files at once from the browser. */
const PARALLEL = 2;
/** So many files announced per request (the server takes 1000). */
const BATCH = 500;
/** Waiting time after a failure (ms); the last one repeats. */
const WAITS = [2_000, 5_000, 15_000, 30_000];
const GIVE_UP = 40;

export type OnExists = "overwrite" | "different" | "skip" | "rename";
export type TransferState = "receiving" | "waiting" | "running" | "paused" | "failed" | "done" | "skipped";

export interface Transfer {
  id: string;
  connection_id: string;
  direction: "up" | "down";
  path: string;
  is_dir: boolean;
  state: TransferState;
  size: number;
  done: number;
  error: string | null;
  tries: number;
  next_at: string | null;
  finished_at: string | null;
}

export interface Queue {
  items: Transfer[];
  counts: Partial<Record<TransferState, { count: number; size: number; done: number }>>;
  truncated: boolean;
}

export interface QueueItem {
  path: string;
  node_id?: string;
  folder_id?: string;
}

export const getQueue = (): Promise<Queue> => api.request<Queue>("GET", `${API}/queue`);

export async function act(action: "pause" | "resume" | "remove" | "clear", ids?: string[]): Promise<void> {
  await api.request("POST", `${API}/queue/action`, { action, ids: ids ?? null });
  changed();
}

export async function enqueue(
  connection: string,
  direction: "up" | "down",
  items: QueueItem[],
  onExists: OnExists,
): Promise<void> {
  await api.request("POST", `${API}/queue`, { connection_id: connection, direction, items, on_exists: onExists });
  changed();
}

// -- telling the queue on the page that something changed --------------------------------------------

const listeners = new Set<() => void>();
export function onChange(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
function changed(): void {
  for (const fn of listeners) fn();
}

// -- sending from the browser ------------------------------------------------------------------------

interface Job {
  id: string;
  file: Blob;
  offset: number;
}

type Put = (id: string, offset: number, piece: Blob) => Promise<{ done: number; complete: boolean }>;

const putPiece: Put = async (id, offset, piece) => {
  const res = await api.rawRequest(`${API}/queue/${id}/data?offset=${offset}`, { method: "PUT", body: piece });
  return (await res.json()) as { done: number; complete: boolean };
};

const sleep = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));

/** Can waiting help? No connection, a server that is restarting, or too busy. */
function temporary(e: unknown): boolean {
  return e instanceof ApiError && (e.status === 0 || e.status === 429 || e.status >= 500) && e.status !== 507;
}

/** Sends one file from `offset`, in pieces. Resolves when it is complete or no longer wanted. */
export async function sendFile(
  job: Job,
  put: Put = putPiece,
  wait: (ms: number) => Promise<void> = sleep,
): Promise<void> {
  let failures = 0;
  while (job.offset < job.file.size) {
    try {
      const r = await put(job.id, job.offset, job.file.slice(job.offset, job.offset + PIECE));
      failures = 0;
      job.offset = r.done;
      if (r.complete) return;
    } catch (e) {
      if (e instanceof ApiError && e.code === "extern_offset" && typeof e.params?.done === "number") {
        // A piece did arrive, only the answer got lost
        job.offset = e.params.done;
        if (++failures > GIVE_UP) throw e;
        continue;
      }
      if (e instanceof ApiError && e.status === 404) return; // removed from the queue
      if (!temporary(e) || ++failures > GIVE_UP) throw e;
      await wait(WAITS[Math.min(failures, WAITS.length) - 1]);
    }
  }
}

const jobs: Job[] = [];
const busy = new Map<string, Job>();
let onFailure: (e: unknown) => void = () => {};

/** Is this file being sent from this page (or waiting for its turn)? */
export function isSending(id: string): boolean {
  return busy.has(id) || jobs.some((j) => j.id === id);
}
export const sendingCount = (): number => busy.size + jobs.length;

function warn(e: BeforeUnloadEvent): void {
  e.preventDefault();
}

function next(): void {
  while (busy.size < PARALLEL) {
    const job = jobs.shift();
    if (!job) break;
    busy.set(job.id, job);
    void sendFile(job)
      .catch((e) => onFailure(e))
      .finally(() => {
        busy.delete(job.id);
        changed();
        next();
      });
  }
  if (sendingCount() > 0) window.addEventListener("beforeunload", warn);
  else window.removeEventListener("beforeunload", warn);
}

/** Everything of a selection or a drop: first the names, then the content. */
export async function uploadAll(
  connection: string,
  path: string,
  picked: Collected,
  onExists: OnExists,
  failed: (e: unknown) => void,
): Promise<number> {
  onFailure = failed;
  // Folders with something in them come along with their files
  const full = new Set<string>();
  for (const f of picked.files) {
    for (let i = f.path.lastIndexOf("/"); i > 0; i = f.path.lastIndexOf("/", i - 1)) full.add(f.path.slice(0, i));
  }
  const empty = picked.dirs.filter((d) => !full.has(d));
  const all = [
    ...empty.map((name) => ({ name, size: 0, is_dir: true, file: null as File | null })),
    ...picked.files.map((f) => ({ name: f.path, size: f.file.size, is_dir: false, file: f.file as File | null })),
  ];
  for (let i = 0; i < all.length; i += BATCH) {
    const part = all.slice(i, i + BATCH);
    const rows = await api.request<{ id: string; done: number; complete: boolean }[]>("POST", `${API}/queue/upload`, {
      connection_id: connection,
      path,
      on_exists: onExists,
      files: part.map(({ name, size, is_dir }) => ({ name, size, is_dir })),
    });
    rows.forEach((row, n) => {
      const file = part[n].file;
      if (file && !row.complete && !isSending(row.id)) jobs.push({ id: row.id, file, offset: row.done });
    });
    next();
    changed();
  }
  return all.length;
}

// -- the choice "if it already exists" ----------------------------------------------------------------

const EXISTS_KEY = "extern.exists";
export const ON_EXISTS: readonly OnExists[] = ["overwrite", "different", "skip", "rename"];

export function savedExists(): OnExists {
  try {
    const v = localStorage.getItem(EXISTS_KEY) as OnExists | null;
    return v && ON_EXISTS.includes(v) ? v : "overwrite";
  } catch {
    return "overwrite";
  }
}

export function saveExists(v: OnExists): void {
  try {
    localStorage.setItem(EXISTS_KEY, v);
  } catch {
    /* private window */
  }
}
