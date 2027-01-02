// De aanroepen van Voeding (app/routers/voeding.py): het tabblad Voeding in Sport, het
// voedingsdeel van wger.

import { api } from "../api";
import { errorText } from "../i18n";
import { toast } from "../ui/toast";

export const V = "/api/v1/voeding";

export const NUTRIENTS = ["kcal", "protein", "carbs", "sugar", "fat", "sat_fat", "fiber", "salt"] as const;
export type Nutrient = (typeof NUTRIENTS)[number];
export type Totals = Record<Nutrient, number>;
export const GOALS = ["kcal", "protein", "carbs", "fat", "fiber"] as const;
export type Goal = (typeof GOALS)[number];
export type Goals = Record<Goal, number | null>;

/** A goal for protein, carbohydrates or fat can also be a share of the energy goal ("pct") or
 *  grams per kg of body weight ("gkg"); "g" is plain grams (app/voeding/goals.py). */
export const MACROS = ["protein", "carbs", "fat"] as const;
export type Macro = (typeof MACROS)[number];
export const GOAL_UNITS = ["g", "pct", "gkg"] as const;
export type GoalUnit = (typeof GOAL_UNITS)[number];
export type GoalUnits = Partial<Record<Macro, { unit: "pct" | "gkg"; value: number }>>;
/** kcal per gram */
const ENERGY: Record<Macro, number> = { protein: 4, carbs: 4, fat: 9 };
const UNIT_MAX = { pct: 100, gkg: 20 } as const;

export const SCORES = ["a", "b", "c", "d", "e"] as const;
export type Score = (typeof SCORES)[number];

export interface Item {
  id: string;
  name: string;
  brand: string;
  barcode: string;
  kcal: number;
  protein: number;
  carbs: number;
  sugar: number | null;
  fat: number;
  sat_fat: number | null;
  fiber: number | null;
  salt: number | null;
  unit_name: string;
  unit_g: number | null;
  favorite: boolean;
  source: "eigen" | "off" | "wger";
  used?: number;
  /** Nutri-Score "a" to "e", "" when unknown */
  nutriscore?: string;
  /** null = unknown */
  vegan?: boolean | null;
  vegetarian?: boolean | null;
}

/** Een gevonden product van Open Food Facts (nog niet bewaard). */
export type Found = Omit<Item, "id" | "favorite" | "used"> & { source_id: string };

export interface Meal {
  id: string;
  name: string;
  time: string;
  items: { item: Item; grams: number }[];
  totals: Totals;
}

export interface Plan {
  id: string;
  name: string;
  /** In kcal and grams: a goal in another unit is worked out by the server */
  goals: Goals;
  goal_units?: GoalUnits;
  only_log: boolean;
  start: string | null;
  end: string | null;
  meals: Meal[];
  totals: Totals;
}

export interface Entry {
  id: string;
  day: string;
  time: string;
  meal: string;
  grams: number;
  note: string;
  item: Item;
  totals: Totals;
}

export interface Diary {
  day: string;
  entries: Entry[];
  totals: Totals;
  goals: Goals | null;
  plan: Plan | null;
}

export interface Overview {
  days: ({ day: string } & Totals)[];
  average: Totals | null;
  goals: Goals | null;
}

export interface WgerResult {
  plans: number;
  meals: number;
  items: number;
  log: number;
  skipped: number;
  source: Record<string, number>;
  /** Diary lines written again (asked with `refresh`) */
  refreshed?: number;
}

export const get = <T>(path: string): Promise<T> => api.request<T>("GET", `${V}${path}`);
export const send = <T>(method: string, path: string, body?: unknown): Promise<T> => api.request<T>(method, `${V}${path}`, body);

export function fail(e: unknown): void {
  toast(errorText(e), { kind: "error" });
}

/** De waarden van een hoeveelheid (per 100 g bewaard). */
export function amount(item: Pick<Item, Nutrient>, grams: number): Totals {
  const f = grams / 100;
  const out = {} as Totals;
  for (const k of NUTRIENTS) out[k] = Math.round((item[k] ?? 0) * f * 10) / 10;
  return out;
}

export function isoDay(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export function shiftDay(day: string, n: number): string {
  const d = new Date(`${day}T12:00:00`);
  d.setDate(d.getDate() + n);
  return isoDay(d);
}

/** The filters of a list of foods: vegan, vegetarian and a Nutri-Score of at most `score`. */
export interface Filters {
  vegan: boolean;
  vegetarian: boolean;
  score: "" | Score;
}

export const NO_FILTERS: Filters = { vegan: false, vegetarian: false, score: "" };

export function filtering(f: Filters): boolean {
  return f.vegan || f.vegetarian || f.score !== "";
}

/** Whether a food passes the filters, as the server decides it (app/voeding/off.py `matches`):
 *  what is unknown does not pass, and what is vegan is vegetarian too. */
export function passes(item: Pick<Item, "nutriscore" | "vegan" | "vegetarian">, f: Filters): boolean {
  if (f.vegan && item.vegan !== true) return false;
  if (f.vegetarian && item.vegetarian !== true && item.vegan !== true) return false;
  if (f.score) {
    const have = scoreOf(item.nutriscore);
    if (!have || have > f.score) return false;
  }
  return true;
}

/** "a" to "e", or "" for anything else. */
export function scoreOf(v: string | null | undefined): "" | Score {
  const s = (v ?? "").trim().toLowerCase();
  return (SCORES as readonly string[]).includes(s) ? (s as Score) : "";
}

/** The filters as the query of /zoeken and /items ("" when none is on; starts with "&"). */
export function filterQuery(f: Filters): string {
  return `${f.vegan ? "&vegan=true" : ""}${f.vegetarian ? "&vegetarian=true" : ""}${f.score ? `&nutriscore=${f.score}` : ""}`;
}

/** A number as typed ("2,5"), or null when it is none or negative. */
export function typed(v: string | undefined): number | null {
  if (!v?.trim()) return null;
  const x = Number(v.trim().replace(",", "."));
  return Number.isFinite(x) && x >= 0 ? x : null;
}

/** One goal as it stands in the form of a plan. */
export interface GoalField {
  value: string;
  unit: GoalUnit;
}
export type GoalForm = Record<Goal, GoalField>;

/** The form of the goals of a plan: a goal in % or g/kg shows that number, not its grams. */
export function goalForm(plan: Pick<Plan, "goals" | "goal_units"> | null): GoalForm {
  const out = {} as GoalForm;
  for (const k of GOALS) {
    const other = (MACROS as readonly string[]).includes(k) ? plan?.goal_units?.[k as Macro] : undefined;
    const v = other ? other.value : plan?.goals[k];
    out[k] = { value: v != null ? String(v) : "", unit: other ? other.unit : "g" };
  }
  return out;
}

/** The goals of the form as the server takes them: grams in goal_*, another unit in goal_units
 *  (the server works out its grams; here that goal is sent empty). */
export function goalsBody(form: GoalForm): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  const units: GoalUnits = {};
  for (const k of GOALS) {
    const f = form[k];
    const v = typed(f.value);
    if (f.unit !== "g" && (MACROS as readonly string[]).includes(k)) {
      out[`goal_${k}`] = null;
      if (v !== null && v > 0) units[k as Macro] = { unit: f.unit, value: Math.min(v, UNIT_MAX[f.unit]) };
    } else out[`goal_${k}`] = v;
  }
  out.goal_units = Object.keys(units).length > 0 ? units : null;
  return out;
}

/** The grams of a goal in another unit, or null when what it depends on is not known: the
 *  energy goal for %, the latest body weight (kg) for g/kg. */
export function goalGrams(key: Macro, unit: GoalUnit, value: number | null, kcal: number | null, weight: number | null): number | null {
  if (value === null) return null;
  if (unit === "g") return value;
  if (unit === "pct") return kcal ? Math.round(((kcal * value) / 100 / ENERGY[key]) * 10) / 10 : null;
  return weight ? Math.round(weight * value * 10) / 10 : null;
}

/** A goal in another unit: the same amount where that can be worked out, otherwise empty. */
export function convertGoal(key: Macro, f: GoalField, to: GoalUnit, kcal: number | null, weight: number | null): GoalField {
  const grams = goalGrams(key, f.unit, typed(f.value), kcal, weight);
  let v: number | null = null;
  if (grams !== null) {
    if (to === "g") v = Math.round(grams * 10) / 10;
    else if (to === "pct") v = kcal ? Math.round((grams * ENERGY[key] * 100) / kcal) : null;
    else v = weight ? Math.round((grams / weight) * 100) / 100 : null;
  }
  return { unit: to, value: v !== null && v > 0 ? String(v) : "" };
}

/** The share of the energy goal that the goals for protein, carbohydrates and fat take
 *  together, in percent (null without an energy goal or when no goal can be worked out). */
export function energyShare(form: GoalForm, weight: number | null): number | null {
  const kcal = typed(form.kcal.value);
  if (!kcal) return null;
  let sum = 0;
  let any = false;
  for (const k of MACROS) {
    const g = goalGrams(k, form[k].unit, typed(form[k].value), kcal, weight);
    if (g === null) continue;
    sum += g * ENERGY[k];
    any = true;
  }
  return any ? Math.round((sum / kcal) * 100) : null;
}
