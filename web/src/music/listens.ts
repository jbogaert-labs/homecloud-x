// Luisterstatistieken, slimme afspeellijsten en ListenBrainz (18-12): de aanroepen, de typen en
// de teller van de speler. De regels staan op de server (app/media/listens.py): een nummer van
// minstens 30 s telt als je de helft hoorde of 4 minuten, wat het eerst komt.
//
// De teller (ListenTracker) telt de tijd dat de speler echt speelde: alleen kleine stapjes vooruit
// van de positie (timeupdate komt een paar keer per seconde). Zoeken of terugspringen telt dus
// niet mee. Per keer afspelen meldt hij één keer, zodra de drempel gehaald is; de server telt
// een dubbele melding (een tweede tabblad, een nieuwe poging) toch maar één keer.

import { api } from "../api";
import type { AlbumCard, Track } from "../media/types";

const MEDIA = "/api/v1/media";

export const MIN_TRACK_MS = 30_000;
export const CAP_MS = 4 * 60_000;
/** Een sprong groter dan dit (s) tussen twee timeupdates is zoeken, geen luisteren. */
export const STEP_MAX_S = 2;

export type SmartKind = "most_played" | "forgotten" | "recent";
export const SMART_KINDS: readonly SmartKind[] = ["most_played", "forgotten", "recent"];

export interface ListenOut {
  counted: boolean;
  reason?: "short" | "duplicate" | "not_music" | null;
}

export interface SmartTrack {
  track: Track;
  album?: string | null;
  cover?: string | null;
  plays: number;
  last_played?: string | null;
}

export interface SmartList {
  kind: SmartKind;
  items: SmartTrack[];
}

export interface ListenStats {
  days: number;
  plays: number;
  listened_ms: number;
  tracks: number;
  artists: number;
  top_tracks: SmartTrack[];
  top_artists: { key: string; name: string; plays: number }[];
  top_albums: { album: AlbumCard; plays: number }[];
  per_day: { day: string; plays: number }[];
}

export interface LinkState {
  connected: boolean;
  username?: string | null;
  ok: boolean;
  error?: string | null;
  waiting: number;
  sent: number;
  last_sent_at?: string | null;
}

// --- de aanroepen ---

/** POST /media/listens */
export function reportListen(nodeId: string, playedMs: number, listenedAt?: string): Promise<ListenOut> {
  return api.request<ListenOut>("POST", `${MEDIA}/listens`, {
    node_id: nodeId,
    played_ms: Math.round(playedMs),
    ...(listenedAt ? { listened_at: listenedAt } : {}),
  });
}

/** DELETE /media/listens → 204 */
export function forgetListens(): Promise<void> {
  return api.request<void>("DELETE", `${MEDIA}/listens`);
}

/** GET /media/listens/stats?days= */
export function getListenStats(days: number): Promise<ListenStats> {
  return api.request<ListenStats>("GET", `${MEDIA}/listens/stats?days=${days}`);
}

/** GET /media/smart/{kind}?limit=&days= */
export function getSmart(kind: SmartKind, opts: { limit?: number; days?: number } = {}): Promise<SmartList> {
  const q = new URLSearchParams();
  if (opts.limit) q.set("limit", String(opts.limit));
  if (opts.days) q.set("days", String(opts.days));
  const s = q.toString();
  return api.request<SmartList>("GET", `${MEDIA}/smart/${kind}${s ? `?${s}` : ""}`);
}

/** GET /media/listenbrainz */
export function getListenBrainz(): Promise<LinkState> {
  return api.request<LinkState>("GET", `${MEDIA}/listenbrainz`);
}

/** PUT /media/listenbrainz {token} | 422 listenbrainz_token | 503 listenbrainz_unreachable */
export function connectListenBrainz(token: string): Promise<LinkState> {
  return api.request<LinkState>("PUT", `${MEDIA}/listenbrainz`, { token });
}

/** DELETE /media/listenbrainz → 204 */
export function disconnectListenBrainz(): Promise<void> {
  return api.request<void>("DELETE", `${MEDIA}/listenbrainz`);
}

// --- de regel en de teller (puur) ---

/** Hoeveel ms je moet horen; null: dit nummer telt nooit (korter dan 30 s). */
export function thresholdMs(durationMs: number | null | undefined): number | null {
  if (!durationMs || durationMs <= 0) return CAP_MS;
  if (durationMs < MIN_TRACK_MS) return null;
  return Math.min(Math.floor(durationMs / 2), CAP_MS);
}

/** Telt de tijd per keer afspelen en meldt één keer (report) als de drempel gehaald is. */
export class ListenTracker {
  private uid: string | null = null;
  private nodeId = "";
  private durationMs: number | null = null;
  private last: number | null = null;
  private playedMs = 0;
  private startedAt = "";
  private done = false;

  constructor(private readonly report: (nodeId: string, playedMs: number, startedAt: string) => void) {}

  /** Een nieuw nummer (of hetzelfde opnieuw van voren): de teller begint opnieuw. */
  start(uid: string, nodeId: string, durationMs: number | null | undefined, now: Date = new Date()): void {
    this.uid = uid;
    this.nodeId = nodeId;
    this.durationMs = durationMs ?? null;
    this.last = null;
    this.playedMs = 0;
    this.startedAt = now.toISOString();
    this.done = false;
  }

  /** De positie (s) van het huidige nummer; playing false: alleen onthouden, niet tellen. */
  update(uid: string, position: number, durationS: number | null, playing: boolean): void {
    if (uid !== this.uid) return;
    if (durationS && durationS > 0) this.durationMs = Math.round(durationS * 1000);
    const prev = this.last;
    this.last = position;
    if (prev === null) return;
    const step = position - prev;
    // Terug naar het begin (opnieuw afspelen, "vorige" na een paar seconden): een nieuwe keer
    if (step < -STEP_MAX_S && position < STEP_MAX_S) {
      this.start(uid, this.nodeId, this.durationMs);
      this.last = position;
      return;
    }
    if (!playing || this.done) return;
    if (step > 0 && step <= STEP_MAX_S) this.playedMs += step * 1000;
    const need = thresholdMs(this.durationMs);
    if (need !== null && this.playedMs >= need) {
      this.done = true;
      this.report(this.nodeId, this.playedMs, this.startedAt);
    }
  }

  /** Voor de tests */
  get played(): number {
    return this.playedMs;
  }

  get reported(): boolean {
    return this.done;
  }
}
