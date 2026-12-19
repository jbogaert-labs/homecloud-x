// Muziek → Luisteren (18-12): statistieken, slimme afspeellijsten en ListenBrainz; de aanroepen en
// de typen. De teller van de speler staat in teller.ts (de speler laadt hem bij het eerste nummer).

import { api } from "../api";
import type { AlbumCard, Track } from "../media/types";

const MEDIA = "/api/v1/media";

export type SmartKind = "most_played" | "forgotten" | "recent";
export const SMART_KINDS: readonly SmartKind[] = ["most_played", "forgotten", "recent"];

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
