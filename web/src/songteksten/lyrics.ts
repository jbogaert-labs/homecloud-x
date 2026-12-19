// Songteksten bij het nummer dat speelt (plugin songteksten): GET /api/v1/media/lyrics/{node}.
// Met tijden (LRC) licht de regel op die nu gezongen wordt; zonder tijden is het gewone tekst.
// Per nummer één keer gevraagd (in het geheugen, hooguit CACHE_MAX nummers): terug naar een
// nummer of het paneel opnieuw openen kost geen nieuwe vraag.

import { api } from "../api";

export interface LyricLine {
  /** Wanneer de regel begint (ms), of null zonder tijden */
  ms: number | null;
  text: string;
}

export interface Lyrics {
  source: "file" | "tag" | null;
  synced: boolean;
  lines: LyricLine[];
}

const CACHE_MAX = 50;
const cache = new Map<string, Promise<Lyrics>>();

/** De songtekst van een nummer (een fout gaat niet in de cache: de volgende keer opnieuw). */
export function getLyrics(nodeId: string): Promise<Lyrics> {
  const hit = cache.get(nodeId);
  if (hit) return hit;
  const p = api.request<Lyrics>(
    "GET",
    `/api/v1/media/lyrics/${encodeURIComponent(nodeId)}`,
  );
  cache.set(nodeId, p);
  p.catch(() => cache.delete(nodeId));
  while (cache.size > CACHE_MAX) {
    const oldest = cache.keys().next().value;
    if (oldest === undefined) break;
    cache.delete(oldest);
  }
  return p;
}

/** Voor de tests. */
export function clearLyricsCache(): void {
  cache.clear();
}

/** De regel die nu speelt: de laatste met ms <= positie, of -1 (voor de eerste regel, of
 * zonder tijden). De regels staan op volgorde van tijd (de server sorteert ze). */
export function activeLine(
  lines: readonly LyricLine[],
  positionS: number,
): number {
  const ms = positionS * 1000;
  let lo = 0;
  let hi = lines.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    const at = lines[mid].ms;
    if (at === null) return -1;
    if (at <= ms) {
      found = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  return found;
}
