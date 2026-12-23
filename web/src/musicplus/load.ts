// Loading one track for the gapless run (music/gapless.ts), also when the connection is lost.
//
// A long track fills the buffer, and then its response stays open for as long as it plays. A
// connection that drops in that time is no reason to stop: what arrived stays in the buffer, and
// the rest comes with a Range request from the first missing byte. If-Range and the ETag make sure
// that it is still the same content. Only when that is impossible does the error go to the run,
// which starts the track over with a new session or reports it.
//
// Its own chunk (the budget of music): the player asks for it when the first track starts.
// Only types from the player: an import of its code would split it into more chunks.

import type { RunDeps, RunTrack } from "../music/gapless";

/** Bytes per appendBuffer. */
const CHUNK_BYTES = 256 * 1024;
/** Tries to resume without receiving a byte in between: 1, 2, 4, 8, 15, 15, 15 s apart. */
export const RESUME_RETRIES = 8;
const RESUME_WAIT_MAX_MS = 15_000;

/** How far a track has been received, to go on after a lost connection. */
interface Progress {
  /** Bytes received (all of them are in the buffer once stream() stops) */
  received: number;
  /** The ETag of the first response: only the same content may be continued */
  etag: string | null;
  /** The whole length, or null if the server does not know it yet */
  total: number | null;
}

/** The connection was lost, or the server cannot continue right now: resuming makes sense. */
class Lost extends Error {
  constructor(
    readonly reason: unknown,
    /** The session is gone: a new one first */
    readonly renew = false,
  ) {
    super("lost");
  }
}

export interface Host {
  deps: Pick<RunDeps, "classify" | "fetch" | "prepare" | "responseError" | "sleep">;
  /** Aborted when the run closes */
  signal: AbortSignal;
  /** The track goes on with this new session; the old one is released */
  renewed(track: RunTrack): void;
  append(data: Uint8Array): Promise<void>;
}

const ABORT = (): DOMException => new DOMException("aborted", "AbortError");

function isAbortError(e: unknown): boolean {
  return typeof e === "object" && e !== null && (e as { name?: unknown }).name === "AbortError";
}

/** A length from a header, or null. */
function length(value: string | null | undefined): number | null {
  return value && /^\d+$/.test(value) ? Number(value) : null;
}

/** Loads the whole track; after a lost connection it continues where it stopped. Any
 * other error, or no progress after RESUME_RETRIES tries: throws the cause, and the run starts
 * the track over or gives up. */
export async function loadTrack(track: RunTrack, host: Host): Promise<void> {
  const at: Progress = { received: 0, etag: null, total: null };
  let current = track;
  let tries = 0;
  for (;;) {
    const before = at.received;
    try {
      await stream(current, host, at);
      return;
    } catch (e) {
      if (host.signal.aborted) throw ABORT();
      if (!(e instanceof Lost)) throw e;
      if (at.received > before) tries = 0;
      // Nothing received yet, or no way to tell that it is the same content: start over
      if (at.received === 0 || !at.etag || ++tries >= RESUME_RETRIES) throw e.reason;
      await host.deps.sleep(Math.min(1000 * 2 ** (tries - 1), RESUME_WAIT_MAX_MS));
      if (host.signal.aborted) throw ABORT();
      if (e.renew) {
        const fresh = await renew(track.key, host);
        if (host.signal.aborted) {
          fresh?.release();
          throw ABORT();
        }
        if (!fresh) continue; // no connection yet: the old session answers 410 again
        current.release();
        current = fresh;
        host.renewed(fresh);
        if (fresh.sequence !== track.sequence || fresh.mime !== track.mime) throw e.reason;
      }
    }
  }
}

/** A new session for the track that is loading; null while the server cannot be reached. */
async function renew(key: string, host: Host): Promise<RunTrack | null> {
  try {
    const fresh = await host.deps.prepare(key);
    if (!fresh) throw ABORT();
    return fresh;
  } catch (e) {
    const kind = host.deps.classify(e).kind;
    if (kind === "retry" || kind === "wait") return null;
    throw e;
  }
}

/** The request for the track, or for what is missing of it. null: it was complete already. */
async function request(track: RunTrack, host: Host, at: Progress): Promise<{ res: Response; skip: number } | null> {
  const resume = at.received > 0 && at.etag !== null;
  if (resume && at.received === at.total) return null;
  let res: Response;
  try {
    res = await host.deps.fetch(track.url, {
      credentials: "omit",
      cache: "no-store",
      signal: host.signal,
      ...(resume ? { headers: { Range: `bytes=${at.received}-`, "If-Range": at.etag as string } } : {}),
    });
  } catch (e) {
    throw isAbortError(e) ? e : new Lost(e);
  }
  // Exactly at the end of a file whose length was not known before
  if (resume && res.status === 416 && res.headers.get("Content-Range") === `bytes */${at.received}`) return null;
  if (!res.ok) {
    const e = await host.deps.responseError(res);
    const kind = host.deps.classify(e).kind;
    throw kind === "retry" || kind === "wait" || kind === "renew" ? new Lost(e, kind === "renew") : e;
  }
  const etag = res.headers.get("ETag");
  if (!resume) {
    // Compressed on the way: byte positions do not match the file, so no resuming
    const plain = !res.headers.has("Content-Encoding");
    at.etag = plain ? etag : null;
    at.total = plain ? length(res.headers.get("Content-Length")) : null;
    return { res, skip: 0 };
  }
  const range = /^bytes (\d+)-\d+\/(\d+|\*)$/.exec(res.headers.get("Content-Range") ?? "");
  const from = res.status === 206 ? Number(range?.[1] ?? Number.NaN) : 0;
  if (etag !== at.etag || (from !== 0 && from !== at.received) || Number.isNaN(from)) {
    void res.body?.cancel().catch(() => undefined);
    throw new Error("the content changed while loading");
  }
  at.total = res.status === 206 ? length(range?.[2]) : length(res.headers.get("Content-Length"));
  // Without Range (audio.mp4 while it is being made): the same bytes from the start, so skip
  return { res, skip: at.received - from };
}

/** Fetches the track (or the rest of it) and appends it in chunks. */
async function stream(track: RunTrack, host: Host, at: Progress): Promise<void> {
  const got = await request(track, host, at);
  if (!got) return;
  const { res } = got;
  let { skip } = got;
  const body = res.body;
  if (!body) {
    await host.append(new Uint8Array(await res.arrayBuffer()));
    return;
  }
  const reader = body.getReader();
  const parts: Uint8Array[] = [];
  let size = 0;
  const flush = async () => {
    if (!size) return;
    const all = new Uint8Array(size);
    let at = 0;
    for (const p of parts) {
      all.set(p, at);
      at += p.byteLength;
    }
    parts.length = 0;
    size = 0;
    await host.append(all);
  };
  try {
    for (;;) {
      let next: Awaited<ReturnType<typeof reader.read>>;
      try {
        next = await reader.read();
      } catch (e) {
        if (host.signal.aborted || isAbortError(e)) throw ABORT();
        await flush(); // what did arrive is good, and at.received counts it
        throw new Lost(e);
      }
      if (host.signal.aborted) throw ABORT();
      if (next.done) break;
      const value = skip > 0 ? next.value.subarray(Math.min(skip, next.value.byteLength)) : next.value;
      skip -= next.value.byteLength - value.byteLength;
      if (!value.byteLength) continue;
      parts.push(value);
      size += value.byteLength;
      at.received += value.byteLength;
      if (size >= CHUNK_BYTES) await flush();
    }
    await flush();
    // Ended without an error, but short (a proxy that closes neatly)
    if (skip > 0 || (at.total !== null && at.received < at.total)) throw new Lost(new Error("the response was cut short"));
  } finally {
    reader.releaseLock();
  }
}

