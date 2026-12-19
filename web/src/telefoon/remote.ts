// Telefoon koppelen (plugin telefoon): dit tabblad als speler voor de afstandsbediening.
//
// - Wat er speelt, lezen we uit de Media Session (titel, artiest, spelen of pauze) die de
//   videospeler en de muziekspeler al vullen, en de positie uit setPositionState (mediaHook.ts).
// - Een opdracht ("telefoon_bediening" van de server, alleen voor dit tabblad) gebruikt dezelfde
//   knoppen als de mediatoetsen van het toetsenbord (mediaHook.ts); zonder knop het <video>- of
//   <audio>-element zelf.
// - Iets openen: een album speelt in de muziekspeler, een video (film of aflevering) opent in
//   /kijken. De browser laat een tabblad pas geluid maken als je er al eens in klikte.
//
// De pure stukken (naam van de browser, de stand, de handtekening) zijn getest in telefoon.test.ts.

import { navigate } from "../router";
import type { ControlIn, PlayerIn, PlayerStatus } from "./api";
import { mediaHandler, mediaPosition } from "./mediaHook";

/** Een korte naam voor deze browser: "Chrome op Windows", "Firefox op Linux", ... */
export function browserName(ua: string, en = false): string {
  const browser = /Edg\//.test(ua)
    ? "Edge"
    : /OPR\//.test(ua)
      ? "Opera"
      : /Firefox\//.test(ua)
        ? "Firefox"
        : /Chrome\//.test(ua)
          ? "Chrome"
          : /Safari\//.test(ua)
            ? "Safari"
            : "Browser";
  const os = /Android/.test(ua)
    ? "Android"
    : /iPhone|iPad|iPod/.test(ua)
      ? "iOS"
      : /Windows/.test(ua)
        ? "Windows"
        : /Mac OS X|Macintosh/.test(ua)
          ? "macOS"
          : /CrOS/.test(ua)
            ? "ChromeOS"
            : /Linux/.test(ua)
              ? "Linux"
              : "";
  // De desktop-app (Tauri) en de app voor de tv zeggen het zelf
  const app = /Tauri/i.test(ua) ? (en ? "Desktop app" : "Desktop-app") : /Web0S|webOS|Tizen/i.test(ua) ? "TV" : "";
  const name = app || browser;
  return os ? `${name} ${en ? "on" : "op"} ${os}` : name;
}

/** Wat voor speler: de tv-stand (webOS, Tizen), de desktop-app, of een gewone browser. */
export function playerKind(ua: string, tvMode: boolean): "browser" | "app" | "tv" {
  if (tvMode || /Web0S|webOS|Tizen/i.test(ua)) return "tv";
  if (/Tauri/i.test(ua)) return "app";
  return "browser";
}

export interface MediaFacts {
  playbackState: string | null;
  title: string;
  artist: string;
  album: string;
  position: { duration: number; position: number; playbackRate: number; at: number } | null;
  element: { paused: boolean; currentTime: number; duration: number; volume: number } | null;
  handlers: readonly string[];
}

/** De stand van dit tabblad zoals de afstandsbediening ze krijgt (puur). */
export function playerState(facts: MediaFacts, now: number): Pick<PlayerIn, "status" | "title" | "subtitle" | "position" | "duration" | "volume" | "can"> {
  const el = facts.element;
  let status: PlayerStatus = "idle";
  if (facts.playbackState === "playing" || (el && !el.paused)) status = "playing";
  else if (facts.playbackState === "paused" || el) status = "paused";
  if (!facts.title && !el) status = "idle";
  let position: number | null = null;
  let duration: number | null = null;
  const p = facts.position;
  if (p && Number.isFinite(p.duration) && p.duration > 0) {
    duration = p.duration;
    const moved = status === "playing" ? ((now - p.at) / 1000) * (p.playbackRate || 1) : 0;
    position = Math.min(p.duration, Math.max(0, p.position + moved));
  } else if (el && Number.isFinite(el.duration) && el.duration > 0) {
    duration = el.duration;
    position = Math.max(0, el.currentTime);
  }
  const can = new Set<string>(["open"]);
  if (status !== "idle") {
    can.add("toggle");
    can.add("seek");
  }
  if (facts.handlers.includes("nexttrack")) can.add("next");
  if (facts.handlers.includes("previoustrack")) can.add("previous");
  if (el) can.add("volume");
  return {
    status,
    title: facts.title.slice(0, 300),
    subtitle: [facts.artist, facts.album].filter(Boolean).join(" · ").slice(0, 300),
    position: position === null ? null : Math.round(position * 10) / 10,
    duration: duration === null ? null : Math.round(duration * 10) / 10,
    volume: el ? Math.round(el.volume * 100) / 100 : null,
    can: [...can].sort(),
  };
}

/** Wat de lijst van een ander toont: verandert dit, dan meteen melden (de positie niet). */
export function signature(s: Pick<PlayerIn, "status" | "title" | "subtitle" | "page" | "can">): string {
  return JSON.stringify([s.status, s.title, s.subtitle, s.page, s.can]);
}

/** Het element dat speelt (of het laatst iets had), of null. */
export function activeMedia(doc: Document = document): HTMLMediaElement | null {
  const all = [...doc.querySelectorAll<HTMLMediaElement>("video, audio")];
  return all.find((el) => !el.paused) ?? all.find((el) => !!el.currentSrc) ?? null;
}

const ACTIONS: readonly MediaSessionAction[] = [
  "play",
  "pause",
  "stop",
  "nexttrack",
  "previoustrack",
  "seekto",
  "seekforward",
  "seekbackward",
];

/** Wat er in dit tabblad speelt. */
export function readFacts(): MediaFacts {
  const ms = typeof navigator !== "undefined" ? navigator.mediaSession : undefined;
  const meta = ms?.metadata ?? null;
  const el = activeMedia();
  return {
    playbackState: ms?.playbackState ?? null,
    title: meta?.title ?? "",
    artist: meta?.artist ?? "",
    album: meta?.album ?? "",
    position: mediaPosition(),
    element: el ? { paused: el.paused, currentTime: el.currentTime, duration: el.duration, volume: el.volume } : null,
    handlers: ACTIONS.filter((a) => !!mediaHandler(a)),
  };
}

function call(action: MediaSessionAction, details: Partial<MediaSessionActionDetails> = {}): boolean {
  const h = mediaHandler(action);
  if (!h) return false;
  try {
    h({ action, ...details } as MediaSessionActionDetails);
    return true;
  } catch {
    return false;
  }
}

function isMusic(el: HTMLMediaElement | null): boolean {
  return !!el && el.classList.contains("music-audio");
}

/** Een opdracht van de afstandsbediening uitvoeren in dit tabblad. */
export async function execute(cmd: ControlIn): Promise<void> {
  const el = activeMedia();
  const facts = readFacts();
  const playing = facts.playbackState === "playing" || (!!el && !el.paused);
  switch (cmd.action) {
    case "play":
      if (!call("play")) await el?.play().catch(() => {});
      return;
    case "pause":
      if (!call("pause")) el?.pause();
      return;
    case "toggle":
      return execute({ action: playing ? "pause" : "play" });
    case "stop":
      if (!call("stop") && !call("pause")) el?.pause();
      return;
    case "next":
      call("nexttrack");
      return;
    case "previous":
      call("previoustrack");
      return;
    case "seek": {
      const to = Math.max(0, cmd.value ?? 0);
      if (!call("seekto", { seekTime: to }) && el) el.currentTime = to;
      return;
    }
    case "seekby": {
      const by = cmd.value ?? 0;
      const st = playerState(facts, Date.now());
      const now = st.position ?? el?.currentTime ?? 0;
      const to = Math.max(0, now + by);
      if (!call("seekto", { seekTime: to })) {
        if (!call(by >= 0 ? "seekforward" : "seekbackward", { seekOffset: Math.abs(by) }) && el) el.currentTime = to;
      }
      return;
    }
    case "volume": {
      const v = Math.max(0, Math.min(1, cmd.value ?? 1));
      if (isMusic(el)) {
        const m = await import("../music/player");
        m.player.setVolume(v);
      } else if (el) {
        el.volume = v;
        el.muted = v === 0;
      }
      return;
    }
    case "open": {
      const item = cmd.item;
      if (!item) return;
      if (item.kind === "video") {
        navigate(`/kijken/${encodeURIComponent(item.id)}`);
        return;
      }
      const [{ getAlbum }, { player }, { toQueue }] = await Promise.all([
        import("../media/api"),
        import("../music/player"),
        import("../music/tracks"),
      ]);
      const detail = await getAlbum(item.id);
      const items = detail.tracks.map((tr) => toQueue(tr, detail.album));
      player.playItems(items, 0);
      return;
    }
  }
}
