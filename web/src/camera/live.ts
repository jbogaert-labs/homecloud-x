// Smooth live view (recorder 1.3.0): the camera's own video, unchanged, as an endless fragmented mp4.
// Through Media Source Extensions rather than <video src>, so that the player can stay close to now
// (a <video> falls further behind with every hiccup) and knows beforehand whether the browser can
// play this codec (H.265 often not).

/** Seconds behind the newest picture: from here a little faster, from here skip ahead. */
const DRIFT_S = 1.5;
const JUMP_S = 4;
const KEEP_S = 20;

const hex = (n: number) => n.toString(16).padStart(2, "0");

function find(b: Uint8Array, name: string): number {
  const [w, x, y, z] = [...name].map((c) => c.charCodeAt(0));
  for (let i = 0; i + 4 <= b.length; i++) {
    if (b[i] === w && b[i + 1] === x && b[i + 2] === y && b[i + 3] === z) return i + 4;
  }
  return -1;
}

/** The codec string from the head of the mp4 (ftyp + moov), or null when it is neither H.264 nor
 * H.265. */
export function codecOf(head: Uint8Array): string | null {
  const avc = find(head, "avcC");
  if (avc > 0 && avc + 4 <= head.length)
    return `avc1.${hex(head[avc + 1]!)}${hex(head[avc + 2]!)}${hex(head[avc + 3]!)}`;
  const c = find(head, "hvcC");
  if (c < 0 || c + 13 > head.length) return null;
  const first = head[c + 1]!;
  const space = ["", "A", "B", "C"][first >> 6]!;
  // The compatibility flags go into the string with their bits in reverse
  let flags = 0;
  for (let i = 0; i < 32; i++) if ((head[c + 2 + (i >> 3)]! >> (7 - (i & 7))) & 1) flags += 2 ** i;
  const rest = [...head.slice(c + 6, c + 12)];
  while (rest.length > 0 && rest[rest.length - 1] === 0) rest.pop();
  const tag = find(head, "hvc1") > 0 ? "hvc1" : "hev1";
  const level = `${first & 0x20 ? "H" : "L"}${head[c + 12]}`;
  return [tag, `${space}${first & 0x1f}`, flags.toString(16), level, ...rest.map((x) => x.toString(16))].join(".");
}

/** Where the head ends: the start of the first moof, or -1 when it is not complete yet. */
export function headEnd(b: Uint8Array): number {
  let at = 0;
  while (at + 8 <= b.length) {
    const size = b[at]! * 2 ** 24 + b[at + 1]! * 2 ** 16 + b[at + 2]! * 2 ** 8 + b[at + 3]!;
    if (String.fromCharCode(b[at + 4]!, b[at + 5]!, b[at + 6]!, b[at + 7]!) === "moof") return at;
    if (size < 8) return -1;
    at += size;
  }
  return -1;
}

/** What to do with this distance to the newest picture. */
export function catchUp(behind: number): "jump" | "faster" | "normal" {
  return behind > JUMP_S ? "jump" : behind > DRIFT_S ? "faster" : "normal";
}

function join(a: Uint8Array, b: Uint8Array): Uint8Array<ArrayBuffer> {
  const out = new Uint8Array(a.length + b.length);
  out.set(a);
  out.set(b, a.length);
  return out;
}

type SourceType = typeof MediaSource;
function sourceType(): SourceType | null {
  const w = window as unknown as { ManagedMediaSource?: SourceType; MediaSource?: SourceType };
  return w.ManagedMediaSource ?? w.MediaSource ?? null;
}

export function canStream(): boolean {
  return typeof window !== "undefined" && sourceType() !== null;
}

/** "codec": this browser cannot play it, trying again is no use. */
export type LiveEnd = "codec" | "ended";

/** Plays the live video at url in this element until stop() or the end of the stream. */
export function playLive(
  video: HTMLVideoElement,
  url: string,
  on: { playing(): void; end(why: LiveEnd): void },
): () => void {
  const Source = sourceType();
  const abort = new AbortController();
  let stopped = false;
  let objectUrl: string | null = null;
  const stop = () => {
    if (stopped) return;
    stopped = true;
    abort.abort();
    video.removeAttribute("src");
    video.load();
    if (objectUrl) URL.revokeObjectURL(objectUrl);
  };
  const end = (why: LiveEnd) => {
    if (stopped) return;
    stop();
    on.end(why);
  };
  if (!Source) {
    queueMicrotask(() => end("codec"));
    return stop;
  }

  const event = (target: EventTarget, name: string) =>
    new Promise<void>((resolve, reject) => {
      target.addEventListener(name, () => resolve(), { once: true, signal: abort.signal });
      target.addEventListener("error", () => reject(new Error(name)), { once: true, signal: abort.signal });
      abort.signal.addEventListener("abort", () => reject(new Error("stopped")), { once: true });
    });

  async function run(Type: SourceType): Promise<void> {
    const r = await fetch(url, { signal: abort.signal });
    if (!r.ok || !r.body) throw new Error(String(r.status));
    const reader = r.body.getReader();
    let head: Uint8Array<ArrayBuffer> = new Uint8Array(0);
    while (headEnd(head) < 0) {
      const { value, done } = await reader.read();
      if (done || head.length > 1_000_000) throw new Error("head");
      head = join(head, value);
    }
    const codec = codecOf(head.slice(0, headEnd(head)));
    const type = `video/mp4; codecs="${codec}"`;
    if (!codec || !Type.isTypeSupported(type)) return end("codec");

    const source = new Type();
    // Safari only opens a ManagedMediaSource when AirPlay is off for this element
    video.disableRemotePlayback = true;
    objectUrl = URL.createObjectURL(source);
    video.src = objectUrl;
    await event(source, "sourceopen");
    const buffer = source.addSourceBuffer(type);
    const settled = async (work: () => void) => {
      const ready = event(buffer, "updateend");
      work();
      await ready;
    };
    let started = false;
    let chunk: Uint8Array<ArrayBuffer> = head;
    for (;;) {
      const next = chunk;
      await settled(() => buffer.appendBuffer(next));
      if (buffer.buffered.length > 0) {
        const newest = buffer.buffered.end(buffer.buffered.length - 1);
        const oldest = buffer.buffered.start(0);
        const step = catchUp(newest - video.currentTime);
        if (!started || step === "jump") video.currentTime = Math.max(oldest, newest - 0.4);
        video.playbackRate = started && step === "faster" ? 1.1 : 1;
        if (!started) {
          started = true;
          await video.play();
          on.playing();
        } else if (video.paused) {
          // The browser paused it (a phone call, the lock screen): there is no pause in live
          void video.play().catch(() => {});
        }
        if (video.currentTime - oldest > KEEP_S * 2)
          await settled(() => buffer.remove(oldest, video.currentTime - KEEP_S));
      }
      const { value, done } = await reader.read();
      if (done) throw new Error("ended");
      chunk = value;
    }
  }
  run(Source).catch(() => end("ended"));
  return stop;
}
