// Foto's zoals in PhotoPrism (api/app/routers/photo_info.py): titel, omschrijving, archief en datum
// bewerken, de kalender, de mappen, camera's en objectieven, en het jaaroverzicht. Ingelogd.

import { api } from "../../api";
import type { PhotoItem } from "../api";

export interface PhotoInfo {
  title: string | null;
  caption: string | null;
  archived: boolean;
  favorite: boolean;
  /** Kloktijd van de foto, als UTC opgeslagen (toon met fmt.wallClock) */
  taken_at: string | null;
  /** De datum is met de hand gezet */
  date_set: boolean;
  /** Een stack: het RAW-bestand met dezelfde naam ernaast */
  raw: string | null;
  raw_name: string | null;
}

export interface PhotoInfoPatch {
  title?: string | null;
  caption?: string | null;
  archived?: boolean;
  /** "2024-06-01T12:30:00": de kloktijd van de foto */
  taken_at?: string;
  reset_date?: boolean;
}

export interface PhotoEdit {
  ids: string[];
  archive?: boolean;
  favorite?: boolean;
  shift_minutes?: number;
  taken_at?: string;
}

export interface CalendarMonth {
  month: string;
  count: number;
  cover: PhotoItem | null;
}

export interface CalendarYear {
  year: number;
  count: number;
  months: CalendarMonth[];
}

export interface PhotoFolder {
  id: string;
  /** Leeg: je hoofdmap */
  name: string;
  parent: string | null;
  count: number;
  latest: string;
  cover: PhotoItem | null;
}

export interface Count {
  key: string;
  count: number;
}

export interface YearReview {
  year: number;
  total: number;
  photos: number;
  videos: number;
  favorites: number;
  days: number;
  months: Count[];
  busiest_day: Count | null;
  first: string | null;
  last: string | null;
  places: { id: number; name: string; country: string; count: number }[];
  countries: number;
  people: { id: string; name: string; count: number }[];
  highlights: PhotoItem[];
  years: number[];
}

/** Hooguit zoveel foto's per POST /photos/edit (de server). */
export const MAX_EDIT = 10_000;

/** De gebeurtenis na een wijziging (de tijdlijn laadt opnieuw). */
export const PHOTOS_CHANGED = "photos.changed";

export const extraApi = {
  info: (id: string) => api.request<PhotoInfo>("GET", `/api/v1/photos/${id}/info`),
  patch: (id: string, body: PhotoInfoPatch) => api.request<PhotoInfo>("PATCH", `/api/v1/photos/${id}/info`, body),
  edit: (body: PhotoEdit) => api.request<{ done: number }>("POST", "/api/v1/photos/edit", body),
  calendar: () => api.request<{ years: CalendarYear[] }>("GET", "/api/v1/photos/calendar"),
  folders: () => api.request<{ folders: PhotoFolder[] }>("GET", "/api/v1/photos/folders"),
  gear: () => api.request<{ cameras: Count[]; lenses: Count[] }>("GET", "/api/v1/photos/gear"),
  year: (year: number) => api.request<YearReview>("GET", `/api/v1/photos/year/${year}`),
};
