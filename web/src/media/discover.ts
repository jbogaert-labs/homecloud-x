// Media zoals Plex (19-12, api/app/media/discover.py): Op mijn lijst, Meer zoals dit, genres,
// filters, Verras me en de kijkgeschiedenis. Typen, aanroepen en kleine pure hulpjes; de
// onderdelen staan in Discover.tsx en HistoryPage.tsx. Hoort bij de lazy chunks van media.

import { api } from "../api";
import { query } from "./api";
import type { Card, LibraryKind, Page } from "./types";

const MEDIA = "/api/v1/media";
const seg = encodeURIComponent;

// --- typen ---

export interface Person {
  name: string;
  job: "director" | "creator" | "cast";
}

/** GET …/items/{id}/about en …/shows/{id}/about */
export interface About {
  genres: string[];
  /** De score van TMDB (0-10), of null */
  rating: number | null;
  people: Person[];
  on_watchlist: boolean;
  similar: Card[];
}

export interface NameCount {
  name: string;
  count: number;
}

/** GET /media/home/more */
export interface HomeMore {
  watchlist: Card[];
  top_rated: Card[];
  because_title: string | null;
  because: Card[];
}

/** GET /media/history/stats */
export interface HistoryStats {
  year: number;
  movies: number;
  episodes: number;
  videos: number;
  hours: number;
  top_genres: NameCount[];
  top_shows: NameCount[];
  busiest_month: number | null;
}

export type WatchedFilter = "unwatched" | "watched" | "progress";
export const WATCHED_FILTERS: readonly WatchedFilter[] = ["unwatched", "progress", "watched"];
export type WatchlistKind = "item" | "show";

/** De filters van de lijst van een bibliotheek (?genre=&person=&watched=&decade=) */
export interface ListFilters {
  genre?: string;
  person?: string;
  watched?: WatchedFilter;
  decade?: number;
}

export interface SurpriseQuery {
  library_id?: string;
  genre?: string;
  max_minutes?: number;
  unwatched?: boolean;
}

// --- aanroepen ---

export function getHomeMore(): Promise<HomeMore> {
  return api.request<HomeMore>("GET", `${MEDIA}/home/more`);
}

export function getAbout(kind: WatchlistKind, id: string): Promise<About> {
  const path = kind === "item" ? "items" : "shows";
  return api.request<About>("GET", `${MEDIA}/${path}/${seg(id)}/about`);
}

export function getGenres(libraryId: string): Promise<NameCount[]> {
  return api.request<NameCount[]>("GET", `${MEDIA}/libraries/${seg(libraryId)}/genres`);
}

export function getWatchlist(): Promise<Card[]> {
  return api.request<Card[]>("GET", `${MEDIA}/watchlist`);
}

export function setWatchlist(kind: WatchlistKind, id: string, on: boolean): Promise<{ on_watchlist: boolean }> {
  return api.request<{ on_watchlist: boolean }>(on ? "PUT" : "DELETE", `${MEDIA}/watchlist/${kind}/${seg(id)}`);
}

export function getSurprise(q: SurpriseQuery): Promise<Card | null> {
  return api.request<Card | null>("GET", `${MEDIA}/surprise${query({ ...q })}`);
}

export function getHistory(before?: string | null): Promise<Page<Card>> {
  return api.request<Page<Card>>("GET", `${MEDIA}/history${query({ before: before ?? undefined })}`);
}

export function getHistoryStats(year: number): Promise<HistoryStats> {
  return api.request<HistoryStats>("GET", `${MEDIA}/history/stats${query({ year })}`);
}

// --- hulpjes ---

/** De filters uit de query van de pagina; wat niet klopt, telt niet. */
export function parseFilters(get: (name: string) => string | null): ListFilters {
  const out: ListFilters = {};
  const genre = get("genre")?.trim();
  if (genre) out.genre = genre.slice(0, 60);
  const person = get("person")?.trim();
  if (person) out.person = person.slice(0, 120);
  const watched = get("watched");
  if (watched && (WATCHED_FILTERS as readonly string[]).includes(watched)) out.watched = watched as WatchedFilter;
  const decade = Number(get("decade"));
  if (Number.isInteger(decade) && decade >= 1900 && decade <= 2100 && decade % 10 === 0) out.decade = decade;
  return out;
}

export function hasFilters(f: ListFilters): boolean {
  return Boolean(f.genre || f.person || f.watched || f.decade !== undefined);
}

/** De sleutel van de filters, voor de lijst (een andere filter = een nieuwe lijst) */
export function filtersKey(f: ListFilters): string {
  return [f.genre ?? "", f.person ?? "", f.watched ?? "", f.decade ?? ""].join("|");
}

/** De decennia van de keuzelijst: van nu terug tot 1920 */
export function decades(now: Date = new Date()): number[] {
  const out: number[] = [];
  for (let d = Math.floor(now.getFullYear() / 10) * 10; d >= 1920; d -= 10) out.push(d);
  return out;
}

/** Filters kunnen alleen bij films en series (de gegevens van TMDB) */
export function filtersFor(kind: LibraryKind): boolean {
  return kind === "movies" || kind === "shows";
}

/** De link naar een bibliotheek met één filter (een genre of een persoon), zoals in Plex. */
export function filterHref(libraryId: string, f: ListFilters): string {
  return `/media/bibliotheek/${seg(libraryId)}${query({ genre: f.genre, person: f.person })}`;
}

/** Minuten tot een tijdstip vandaag (of morgen, als het al voorbij is): "past voor 23:00" */
export function minutesUntil(hhmm: string, now: Date = new Date()): number | null {
  const m = /^(\d{1,2}):(\d{2})$/.exec(hhmm.trim());
  if (!m) return null;
  const h = Number(m[1]);
  const min = Number(m[2]);
  if (h > 23 || min > 59) return null;
  const end = new Date(now);
  end.setHours(h, min, 0, 0);
  if (end.getTime() <= now.getTime()) end.setDate(end.getDate() + 1);
  return Math.floor((end.getTime() - now.getTime()) / 60_000);
}

/** Een willekeurige aflevering (Plex: Shuffle), het liefst een die je nog niet zag. */
export function randomEpisode(cards: Card[], rnd: () => number = Math.random): Card | null {
  const playable = cards.filter((c) => c.node_id);
  const fresh = playable.filter((c) => !c.watched);
  const pool = fresh.length ? fresh : playable;
  if (!pool.length) return null;
  return pool[Math.min(pool.length - 1, Math.floor(rnd() * pool.length))] ?? null;
}
