// Muziek zoals Plexamp (19-12, api/app/media/musicplus.py): sterren op nummers, albums en
// artiesten, en radio. Een kleine winkel met de sterren die al bekend zijn, zodat elke lijst ze
// meteen toont; één vraag per lijst (lookup).

import { api } from "../api";
import { errorText, t } from "../i18n";
import type { Track } from "../media/types";
import { toast } from "../ui/toast";
import { player } from "../music/player";
import { toQueue } from "../music/tracks";

const MEDIA = "/api/v1/media";

export type RatingKind = "track" | "album" | "artist";
export type RadioMode = "artist" | "track" | "library" | "favorites";

export interface RadioTrack {
  track: Track;
  album?: string | null;
  cover?: string | null;
}

export interface Radio {
  mode: RadioMode;
  title: string;
  items: RadioTrack[];
}

// --- de sterren ---

const known = new Map<string, number>();
const listeners = new Set<() => void>();
let version = 0;

const key = (kind: RatingKind, target: string) => `${kind}:${target}`;

export function starsOf(kind: RatingKind, target: string): number {
  return known.get(key(kind, target)) ?? 0;
}

export function ratingsVersion(): number {
  return version;
}

export function subscribeRatings(cb: () => void): () => void {
  listeners.add(cb);
  return () => {
    listeners.delete(cb);
  };
}

function changed(): void {
  version++;
  for (const l of [...listeners]) l();
}

/** De sterren van deze nummers, albums of artiesten ophalen (wat nog niet bekend is). */
export async function loadRatings(kind: RatingKind, targets: readonly string[]): Promise<void> {
  const missing = [...new Set(targets)].filter((x) => x && !known.has(key(kind, x))).slice(0, 2000);
  if (!missing.length) return;
  try {
    const found = await api.request<Record<string, number>>("POST", `${MEDIA}/ratings/lookup`, {
      kind,
      targets: missing,
    });
    for (const x of missing) known.set(key(kind, x), found[x] ?? 0);
    changed();
  } catch {
    // zonder sterren gaat alles gewoon door
  }
}

/** Sterren zetten (0 haalt ze weg). */
export async function rate(kind: RatingKind, target: string, stars: number): Promise<void> {
  const before = starsOf(kind, target);
  known.set(key(kind, target), stars);
  changed();
  try {
    await api.request("PUT", `${MEDIA}/ratings/${kind}/${encodeURIComponent(target)}`, { stars });
    toast(stars ? t("musicplus.rated", { n: stars }) : t("musicplus.unrated"));
  } catch (e) {
    known.set(key(kind, target), before);
    changed();
    toast(errorText(e), { kind: "error" });
  }
}

/** De tekst van een beoordeling: "★★★★☆" */
export function starText(stars: number): string {
  const n = Math.max(0, Math.min(5, Math.round(stars)));
  return "★".repeat(n) + "☆".repeat(5 - n);
}

// --- radio ---

export function getRadio(mode: RadioMode, seed?: string): Promise<Radio> {
  const q = new URLSearchParams({ mode });
  if (seed) q.set("seed", seed);
  return api.request<Radio>("GET", `${MEDIA}/radio?${q.toString()}`);
}

/** Een radio starten: ophalen en meteen spelen. */
export async function playRadio(mode: RadioMode, seed?: string): Promise<boolean> {
  try {
    const radio = await getRadio(mode, seed);
    if (!radio.items.length) {
      toast(t("musicplus.radioEmpty"));
      return false;
    }
    player.playItems(
      radio.items.map((x) => toQueue(x.track, x.album ? { title: x.album, cover: x.cover ?? null } : null)),
      0,
    );
    return true;
  } catch (e) {
    toast(errorText(e), { kind: "error" });
    return false;
  }
}
