// De API van Muziek → Herkennen (plugin muziekherkenning, api/app/routers/muziekherkenning.py).
import { api } from "../api";
import type { Track } from "../media/types";
import type { QueueInput } from "../music/queue";

const API = "/api/v1/muziekherkenning";
const enc = encodeURIComponent;

/** Hoe lang de microfoon hooguit opneemt (AudD heeft genoeg aan 10 à 15 s) */
export const RECORD_S = 12;

export interface Status {
  audd: boolean;
  acoustid: boolean;
  top: boolean;
}

export interface Match {
  title: string;
  artist: string;
  bron: "audd" | "acoustid";
  score: number;
  album: string | null;
  year: number | null;
  recording_mbid: string | null;
  artist_mbid: string | null;
  release_mbid: string | null;
  release_group_mbid: string | null;
  duration_ms: number | null;
  link: string | null;
  in_library: string[];
}

export interface Recognized {
  via: "audd" | "acoustid";
  matches: Match[];
}

export interface HistoryItem {
  id: string;
  at: string;
  title: string;
  artist: string;
  album: string | null;
  year: number | null;
  bron: "audd" | "acoustid" | null;
  artist_mbid: string | null;
  release_mbid: string | null;
  link: string | null;
}

export interface ArtistHit {
  mbid: string;
  name: string;
  detail: string | null;
}

export interface Similar {
  mbid: string;
  name: string;
  weight: number;
  library_key: string | null;
}

export interface TopTrack {
  title: string;
  artist: string;
  recording_mbid: string | null;
  release: string | null;
  release_mbid: string | null;
  listens: number;
  duration_ms: number | null;
  in_library: string[];
}

export interface ArtistView {
  artist: ArtistHit;
  library_key: string | null;
  similar: Similar[];
  top: TopTrack[];
}

export function status(): Promise<Status> {
  return api.request<Status>("GET", API);
}

/** Een fragment (een opname of een gekozen bestand) herkennen. */
export async function recognize(
  clip: Blob,
  bron: "opname" | "bestand",
): Promise<Recognized> {
  const res = await api.rawRequest(`${API}/herken?bron=${bron}`, {
    method: "POST",
    body: clip,
    headers: { "Content-Type": clip.type || "application/octet-stream" },
  });
  return (await res.json()) as Recognized;
}

export function history(): Promise<HistoryItem[]> {
  return api.request<HistoryItem[]>("GET", `${API}/geschiedenis`);
}

export function removeHistory(id?: string): Promise<void> {
  return api.request<void>(
    "DELETE",
    id ? `${API}/geschiedenis/${enc(id)}` : `${API}/geschiedenis`,
  );
}

export function searchArtists(q: string): Promise<ArtistHit[]> {
  return api.request<ArtistHit[]>(
    "GET",
    `${API}/artiesten?q=${enc(q.slice(0, 200))}`,
  );
}

export function artist(mbid: string): Promise<ArtistView> {
  return api.request<ArtistView>("GET", `${API}/artiest/${enc(mbid)}`);
}

export function radio(mbid: string, name: string): Promise<Track[]> {
  return api.request<Track[]>(
    "GET",
    `${API}/artiest/${enc(mbid)}/radio?name=${enc(name)}`,
  );
}

/** De voorkant als object-URL (de server haalt hem bij de Cover Art Archive); null zonder. */
export async function coverUrl(
  release: string,
  signal?: AbortSignal,
): Promise<string | null> {
  try {
    const res = await api.rawRequest(`${API}/hoes/${enc(release)}`, { signal });
    return URL.createObjectURL(await res.blob());
  } catch {
    return null;
  }
}

/** Een nummer uit je bibliotheek voor de rij van de speler. */
export function queueItem(
  nodeId: string,
  t: {
    title: string;
    artist: string | null;
    album?: string | null;
    duration_ms?: number | null;
  },
): QueueInput {
  return {
    node_id: nodeId,
    title: t.title,
    artist: t.artist,
    album: t.album ?? null,
    album_id: null,
    duration_ms: t.duration_ms ?? null,
  };
}

export function trackItem(t: Track): QueueInput {
  return {
    node_id: t.node_id,
    title: t.title,
    artist: t.artist,
    album: null,
    album_id: t.album_id,
    duration_ms: t.duration_ms,
  };
}

/** Het adres van Muziek → YouTube met deze zoekterm (YouTubePanel leest ?yt=). */
export function youtubeHref(title: string, artist: string): string {
  return `/muziek?tab=youtube&yt=${enc(`${artist} ${title}`.slice(0, 200))}`;
}

/** Een mimetype dat MediaRecorder hier kan (webm/opus in Chromium en Firefox, mp4 in Safari). */
export function recorderType(): string | undefined {
  if (typeof MediaRecorder === "undefined") return undefined;
  for (const type of [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/ogg;codecs=opus",
    "audio/mp4",
  ]) {
    if (MediaRecorder.isTypeSupported(type)) return type;
  }
  return "";
}
