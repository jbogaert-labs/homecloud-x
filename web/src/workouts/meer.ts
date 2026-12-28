// Workouts, deel 2 (app/routers/workouts_meer.py): profiel (kg/lb, stang, schijven, rust),
// kalender, statistieken, trofeeën, lichaamsmaten, voortgangsfoto's. Plus de eenheid: de server
// bewaart altijd kg; wie lb kiest, ziet en typt lb.

import { useEffect, useState } from "react";
import { get, type Muscle, send } from "./api";

export interface Profile {
  unit: "kg" | "lb";
  height_cm: number | null;
  birth_year: number | null;
  sex: "m" | "v" | "";
  activity: number;
  goal_per_week: number;
  bar_kg: number;
  plates: number[];
  rest_s: number;
  sound: boolean;
  /** Reminders through the notification centre; 0 = off. */
  remind_weigh_days: number;
  remind_routine_days: number;
  /** The blocks of the start screen, in order (home.ts); empty = the default. */
  home: string[];
}

export const DEFAULT_PROFILE: Profile = {
  unit: "kg",
  height_cm: null,
  birth_year: null,
  sex: "",
  activity: 1.375,
  goal_per_week: 3,
  bar_kg: 20,
  plates: [25, 20, 15, 10, 5, 2.5, 1.25],
  rest_s: 90,
  sound: true,
  remind_weigh_days: 0,
  remind_routine_days: 0,
  home: [],
};

let cached: Profile | null = null;
let pending: Promise<Profile> | null = null;
const listeners = new Set<(p: Profile) => void>();

function publish(p: Profile): Profile {
  cached = p;
  for (const l of listeners) l(p);
  return p;
}

export function loadProfile(): Promise<Profile> {
  if (cached) return Promise.resolve(cached);
  pending ??= get<Profile>("/profile").then(
    (p) => {
      cached = p;
      return p;
    },
    () => {
      // Not kept: the next one who asks tries again
      pending = null;
      return DEFAULT_PROFILE;
    },
  );
  return pending;
}

/** The profile as the server has it now (the import from wger fills fields on the server). */
export async function reloadProfile(): Promise<Profile> {
  return publish(await get<Profile>("/profile"));
}

export async function saveProfile(p: Profile): Promise<Profile> {
  return publish(await send<Profile>("PUT", "/profile", p));
}

/** Changes some fields of the profile. Starts from the profile on the server, never from the
 * defaults this page shows while it loads: saving those would wipe the rest. */
export async function patchProfile(patch: Partial<Profile>): Promise<Profile> {
  const base = cached ?? (await get<Profile>("/profile"));
  return saveProfile({ ...base, ...patch });
}

/** Het profiel (eerst de standaard tot het geladen is). */
export function useProfile(): Profile {
  const [p, setP] = useState<Profile>(cached ?? DEFAULT_PROFILE);
  useEffect(() => {
    let live = true;
    void loadProfile().then((x) => live && setP(x));
    listeners.add(setP);
    return () => {
      live = false;
      listeners.delete(setP);
    };
  }, []);
  return p;
}

export const LB = 0.45359237;

/** kg (zoals bewaard) → wat de gebruiker ziet. */
export function shown(kg: number | null | undefined, unit: Profile["unit"]): number | null {
  if (kg === null || kg === undefined) return null;
  return unit === "lb" ? Math.round((kg / LB) * 10) / 10 : kg;
}

/** Wat de gebruiker typte → kg. */
export function stored(v: number | null, unit: Profile["unit"]): number | null {
  if (v === null) return null;
  return unit === "lb" ? Math.round(v * LB * 1000) / 1000 : v;
}

/** De schijven per kant voor een totaal gewicht (in dezelfde eenheid als stang en schijven). */
export function platesFor(total: number, bar: number, plates: readonly number[]): { per: number[]; rest: number } {
  let left = Math.round(((total - bar) / 2) * 1000) / 1000;
  const per: number[] = [];
  if (left <= 0) return { per, rest: Math.max(0, Math.round((total - bar) * 100) / 100) };
  for (const p of [...plates].sort((a, b) => b - a)) {
    while (left + 1e-9 >= p && per.length < 40) {
      per.push(p);
      left = Math.round((left - p) * 1000) / 1000;
    }
  }
  return { per, rest: Math.round(left * 2 * 100) / 100 };
}

/** BMI, en het energieverbruik volgens Mifflin-St Jeor × activiteit. */
export function bmi(weightKg: number, heightCm: number): number {
  const m = heightCm / 100;
  return Math.round((weightKg / (m * m)) * 10) / 10;
}

export function bmr(weightKg: number, heightCm: number, age: number, sex: Profile["sex"]): number {
  const base = 10 * weightKg + 6.25 * heightCm - 5 * age;
  return Math.round(base + (sex === "m" ? 5 : sex === "v" ? -161 : -78));
}

const WAIST = /taille|waist|middel|buikom/i;
const TO_CM: Record<string, number> = { "": 1, cm: 1, mm: 0.1, m: 100, in: 2.54, inch: 2.54, inches: 2.54, '"': 2.54 };

/** The last waist measurement in cm: of the kind of measurement that is named after the waist
 * (Taille, Waist, Middel, Buikomtrek) and holds a length. null when there is none. */
export function waistCm(cats: readonly Pick<MeasureCat, "name" | "unit" | "values">[]): number | null {
  for (const c of cats) {
    const factor = TO_CM[c.unit.trim().toLowerCase()];
    const last = c.values[c.values.length - 1];
    if (!WAIST.test(c.name) || factor === undefined || !last) continue;
    const cm = last.value * factor;
    // A ratio or a percentage under the same name is no waist
    if (cm >= 30 && cm <= 300) return Math.round(cm * 10) / 10;
  }
  return null;
}

/** The waist-to-height ratio, and where it stands: under 0,4 low, under 0,5 healthy, under 0,6
 * raised, else high (the bands of the NICE guideline of 2022). */
export function waistToHeight(waistCmValue: number, heightCm: number): { ratio: number; band: "low" | "healthy" | "raised" | "high" } {
  const ratio = Math.round((waistCmValue / heightCm) * 100) / 100;
  return { ratio, band: ratio < 0.4 ? "low" : ratio < 0.5 ? "healthy" : ratio < 0.6 ? "raised" : "high" };
}

export interface Template {
  n: number;
  name: string;
  name_en: string;
  about: string;
  days: string[];
  items: { day: string; exercise_id: string; sets: number; reps: string }[];
}

export interface CalDay {
  sessions: { id: string; title: string; day: string; routine: boolean }[];
  planned: { routine_id: string; name: string; day: string }[];
  activities: { id: string; name: string; sport: string }[];
  weight: number | null;
}

export interface Stats {
  weeks: number;
  sessions: number;
  muscles: Record<Muscle, { sets: number; volume: number }>;
  total_sessions: number;
  total_kg: number;
  avg_minutes: number | null;
  streak: number;
  longest_streak: number;
  top: { exercise_id: string; sessions: number }[];
}

export interface Trophy {
  id: string;
  kind: string;
  need: number;
  earned: string | null;
  progress: number;
  value: number;
}

export interface MeasureValue {
  id: string;
  day: string;
  /** "" = the one value of the day; "07:30" = one of several. */
  time: string;
  value: number;
  note: string;
}

export interface MeasureCat {
  id: string;
  name: string;
  unit: string;
  /** The heading it is listed under ("" = none). */
  group: string;
  /** "" = a line, "bar" = bars. */
  chart: "" | "bar";
  values: MeasureValue[];
}

export interface Photo {
  id: string;
  day: string;
  note: string;
  node_id: string;
  name: string;
  thumb: string | null;
  large: string | null;
}

/** Vandaag als YYYY-MM-DD (lokale tijd). */
export function todayIso(): string {
  const d = new Date();
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** Een korte pieptoon en trilling (einde van de rust). */
export function beep(sound: boolean): void {
  try {
    navigator.vibrate?.([200, 100, 200]);
  } catch {
    /* geen trilfunctie */
  }
  if (!sound) return;
  try {
    const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctx) return;
    const ctx = new Ctx();
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.frequency.value = 880;
    g.gain.setValueAtTime(0.2, ctx.currentTime);
    g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.6);
    o.connect(g).connect(ctx.destination);
    o.start();
    o.stop(ctx.currentTime + 0.6);
    o.onended = () => void ctx.close();
  } catch {
    /* geen geluid */
  }
}
