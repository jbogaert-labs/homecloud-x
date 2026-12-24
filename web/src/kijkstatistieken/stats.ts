// The answers of the API of Watch statistics, and turning them into the form of the charts.

import { fmt, locale, t } from "../i18n";
import type { Result, Unit } from "../insights/api";

export const API = "/api/v1/kijkstatistieken";
export const PERIODS = ["7", "30", "90", "365", "0"] as const;
export const DEFAULT_DAYS = "30";
export const MODES = ["direct", "remux", "transcode"] as const;
export type Mode = (typeof MODES)[number];
export type Why = keyof typeof import("../i18n/areas/kijkstatistieken.nl").default.why;

export interface Title {
  title: string;
  plays: number;
  hours: number;
  who: number;
}

export interface Stats {
  plays: number;
  hours: number;
  viewers_count: number;
  unit: "day" | "week" | "month";
  days: ({ day: string } & Record<Mode, number>)[];
  hours_of_day: number[];
  weekdays: number[];
  modes: Partial<Record<Mode, number>>;
  clients: { name: string; hours: number }[];
  viewers: { name: string; public: boolean; hours: number; plays: number }[];
  reasons: { name: Why; plays: number }[];
  movies: Title[];
  shows: Title[];
  videos: Title[];
}

export interface Play {
  id: string;
  user: string;
  profile: string | null;
  public: boolean;
  node_id: string | null;
  title: string;
  show: string;
  started_at: string;
  played_ms: number;
  duration_ms: number;
  watched: boolean;
  mode: Mode;
  reasons: Why[];
  source: string;
  client: string;
  ip: string;
}

export const modeName = (m: Mode): string => t(`kijkstatistieken.modes.${m}`);
export const duration = (ms: number): string => fmt.duration(Math.round(ms / 1000));

/** The question to the API from the address of the page; an unknown period is the default. */
export function asked(days: string | null, who: string | null): string {
  const known = PERIODS.find((d) => d === days) ?? DEFAULT_DAYS;
  return new URLSearchParams({ days: known, ...(who ? { user: who } : {}) }).toString();
}

/** Every day has all the ways of playing, so that each keeps its own colour. */
export function daily(s: Stats): Result {
  const rows = s.days.flatMap((d) => MODES.map((m) => ({ key: d.day, series: modeName(m), value: d[m] })));
  return { unit: "hours", rows, total: null, previous: null, bucket: s.unit };
}

export function ranked(rows: (readonly [string, number])[], unit: Unit): Result {
  return {
    unit,
    rows: rows.map(([key, value]) => ({ key, series: null, value })),
    total: null,
    previous: null,
    bucket: null,
  };
}

/** 0 is Monday. */
export function weekdayName(day: number): string {
  const monday = Date.UTC(2024, 0, 1 + day);
  return new Intl.DateTimeFormat(locale() === "nl" ? "nl-BE" : "en-GB", { weekday: "short", timeZone: "UTC" }).format(
    monday,
  );
}
