// An open training keeps working without a connection (docs/workouts.md). What the server
// does not have yet is kept on this device, and sent as soon as the connection is back.
//
// One entry per training in localStorage, "workouts:draft:<user>:<training>": the form that
// still has to go, and the training as the server gave it last, so that the page opens again
// without a connection. The entry goes away once the server has that form.

import { ApiError } from "../api";
import { flatten, fromLocalInput, send, type SessionDetail, type WSet } from "./api";

export interface SessionForm {
  name: string;
  day: string;
  started: string;
  ended: string;
  notes: string;
  impression: number | null;
  sets: WSet[];
}

export interface Draft {
  form: SessionForm;
  detail: SessionDetail;
  /** The server refused this form (a value it does not take): sending it again changes
   * nothing until the user has looked at it. */
  refused?: boolean;
}

const PREFIX = "workouts:draft:";

function limit(v: number | null | undefined, max: number, whole = false): number | null {
  if (v === null || v === undefined || !Number.isFinite(v)) return null;
  const n = Math.min(max, Math.max(0, v));
  return whole ? Math.round(n) : n;
}

/** The body of PUT /sessions/<id>, kept within what the server takes (SessionIn and SetIn in
 * app/routers/workouts.py): a number that is too large must not get the whole training
 * refused, least of all one that was typed without a connection. */
export function sessionBody(f: SessionForm, detail: Pick<SessionDetail, "started_at">): Record<string, unknown> {
  return {
    name: f.name.slice(0, 100),
    day: f.day.slice(0, 60),
    started_at: fromLocalInput(f.started) ?? detail.started_at,
    ended_at: fromLocalInput(f.ended),
    notes: f.notes.slice(0, 20000),
    impression: f.impression,
    sets: flatten(f.sets).map((s) => ({
      ...s,
      reps: limit(s.reps, 10000, true),
      weight: limit(s.weight, 2000),
      seconds: limit(s.seconds, 86400, true),
      distance: limit(s.distance, 1_000_000),
      rir: limit(s.rir, 10),
      rest_s: limit(s.rest_s, 7200, true),
      note: (s.note ?? "").slice(0, 200),
    })),
  };
}

/** No connection, or the server is away for a moment (a proxy answers 502, 503 or 504): worth
 * trying again later. */
export function isOffline(e: unknown): boolean {
  return e instanceof ApiError && (e.code === "network" || e.status === 0 || (e.status >= 502 && e.status <= 504));
}

function storage(): Storage | null {
  try {
    return typeof localStorage === "undefined" ? null : localStorage;
  } catch {
    return null;
  }
}

function key(user: string, id: string): string {
  return `${PREFIX}${user}:${id}`;
}

/** Keeps a form that the server does not have yet. Returns false when the device has no room
 * (or no storage at all): then only the open page holds it. */
export function keepDraft(user: string, id: string, draft: Draft): boolean {
  const s = storage();
  if (!s) return false;
  try {
    s.setItem(key(user, id), JSON.stringify(draft));
    return true;
  } catch {
    return false;
  }
}

export function dropDraft(user: string, id: string): void {
  try {
    storage()?.removeItem(key(user, id));
  } catch {
    /* nothing to drop */
  }
}

export function readDraft(user: string, id: string): Draft | null {
  try {
    const raw = storage()?.getItem(key(user, id));
    if (!raw) return null;
    const d = JSON.parse(raw) as Draft;
    return d && typeof d === "object" && d.form && Array.isArray(d.form.sets) && d.detail ? d : null;
  } catch {
    return null;
  }
}

/** The trainings of this user with a form that still has to go. */
export function draftIds(user: string): string[] {
  const s = storage();
  if (!s) return [];
  const mine = `${PREFIX}${user}:`;
  const out: string[] = [];
  try {
    for (let i = 0; i < s.length; i++) {
      const k = s.key(i);
      if (k?.startsWith(mine)) out.push(k.slice(mine.length));
    }
  } catch {
    return [];
  }
  return out;
}

// The training that is open in the editor: the editor sends that one itself
let open: string | null = null;
export function editing(id: string | null): void {
  open = id;
}

let busy = false;

export interface Flushed {
  /** Forms that reached the server. */
  sent: number;
  /** Forms the server refused: they stay on this device until the training is opened. */
  refused: string[];
}

/** Sends what waits on this device (not the training that is open in the editor). Stops at the
 * first one that fails for lack of a connection. A training that no longer exists is dropped. */
export async function flushDrafts(user: string, put: (id: string, body: Record<string, unknown>) => Promise<unknown> = defaultPut): Promise<Flushed> {
  const out: Flushed = { sent: 0, refused: [] };
  if (busy) return out;
  busy = true;
  try {
    for (const id of draftIds(user)) {
      if (id === open) continue;
      const draft = readDraft(user, id);
      if (!draft) {
        dropDraft(user, id);
        continue;
      }
      if (draft.refused) continue;
      try {
        await put(id, sessionBody(draft.form, draft.detail));
        dropDraft(user, id);
        out.sent++;
      } catch (e) {
        if (isOffline(e)) break;
        if (e instanceof ApiError && e.status === 404) {
          dropDraft(user, id);
        } else if (e instanceof ApiError && e.status >= 400 && e.status < 500 && e.status !== 401 && e.status !== 408 && e.status !== 429) {
          keepDraft(user, id, { ...draft, refused: true });
          out.refused.push(id);
        }
      }
    }
  } finally {
    busy = false;
  }
  return out;
}

function defaultPut(id: string, body: Record<string, unknown>): Promise<unknown> {
  return send("PUT", `/sessions/${id}`, body);
}
