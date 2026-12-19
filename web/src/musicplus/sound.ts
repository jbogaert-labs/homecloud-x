// Volume gelijktrekken en overgangen (19-12, zoals Plexamp): puur, zodat vitest het kan testen.
// Lazy (src/musicplus, het budget van muziek): de speler laadt dit bij het eerste nummer.
// De speler (music/player.ts) zet het volume van het element op volume × gain × fade.
//
// - Gelijktrekken: de ReplayGain van het nummer (REPLAYGAIN_TRACK_GAIN of R128 van Opus, van de
//   server als gain_db). Een element kan niet harder dan 1: positieve waarden doen dus niets,
//   en de meeste nummers worden wat zachter. Zonder tag: PREAMP_NO_TAG (ongeveer het gemiddelde
//   van een modern nummer), zodat een nummer zonder tag niet ineens veel harder klinkt.
// - Overgang: in de laatste FADE seconden zacht uit, in de eerste FADE seconden zacht in. Niet
//   tussen twee nummers die op een album op elkaar volgen (een live- of concept-album loopt door),
//   en niet bij het eerste nummer of het laatste van de rij. Eén element en naadloos afspelen
//   (gapless.ts) laten geen echte overlap toe; dit is een zachte overgang.

import type { PlayerState } from "../music/player";
import type { QueueItem, QueueState } from "../music/queue";

export const NORMALIZE_KEY = "music.normalize";
export const FADE_KEY = "music.fade";
export const FADES: readonly number[] = [0, 2, 4, 6, 10];
const PREAMP_NO_TAG = -7;

function store(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

export function readNormalize(): boolean {
  return store()?.getItem(NORMALIZE_KEY) !== "0";
}

export function saveNormalize(on: boolean): void {
  try {
    store()?.setItem(NORMALIZE_KEY, on ? "1" : "0");
  } catch {
    // privé venster
  }
}

export function readFade(): number {
  const v = Number(store()?.getItem(FADE_KEY));
  return FADES.includes(v) ? v : 0;
}

export function saveFade(s: number): void {
  try {
    store()?.setItem(FADE_KEY, String(FADES.includes(s) ? s : 0));
  } catch {
    // privé venster
  }
}

/** De factor (0-1) voor dit nummer bij gelijktrekken. */
export function gainFactor(gainDb: number | null | undefined, on: boolean): number {
  if (!on) return 1;
  const db = typeof gainDb === "number" && Number.isFinite(gainDb) ? gainDb : PREAMP_NO_TAG;
  return Math.min(1, Math.max(0.05, 10 ** (db / 20)));
}

/** Lopen deze twee nummers op een album door (geen overgang)? */
export function continuous(
  a: Pick<QueueItem, "album_id"> | undefined,
  b: Pick<QueueItem, "album_id"> | undefined,
): boolean {
  return Boolean(a && b && a.album_id && a.album_id === b.album_id);
}

/** De factor (0-1) van de overgang op deze plek in het nummer. */
export function fadeFactor(
  position: number,
  duration: number | null,
  fade: number,
  prev: Pick<QueueItem, "album_id"> | undefined,
  cur: Pick<QueueItem, "album_id"> | undefined,
  next: Pick<QueueItem, "album_id"> | undefined,
): number {
  if (fade <= 0 || !cur) return 1;
  let f = 1;
  if (prev && !continuous(prev, cur) && position < fade) f = Math.min(f, Math.max(0, position / fade));
  if (next && duration !== null && Number.isFinite(duration) && duration > fade * 2 && !continuous(cur, next)) {
    const left = duration - position;
    if (left < fade) f = Math.min(f, Math.max(0, left / fade));
  }
  // Nooit helemaal stil op de grens: anders klinkt het als een hapering
  return Math.max(0.02, f);
}

/** De keuzes uit de browser. */
export function readSound(): { normalize: boolean; fade: number } {
  return { normalize: readNormalize(), fade: readFade() };
}

/** Het volume van het element: wat de gebruiker koos, maal de gain van het nummer en de
 * overgang. Gesproken woord (een luisterboek): alleen het volume van de gebruiker. */
export function volumeFor(
  user: number,
  s: Pick<PlayerState, "normalize" | "fade" | "position" | "duration">,
  q: Pick<QueueState, "items" | "index">,
): number {
  const cur = q.items[q.index];
  if (cur?.spoken) return user;
  const f =
    gainFactor(cur?.gain_db, s.normalize) *
    fadeFactor(s.position, s.duration, s.fade, q.items[q.index - 1], cur, q.items[q.index + 1]);
  return Math.max(0, Math.min(1, user * f));
}
