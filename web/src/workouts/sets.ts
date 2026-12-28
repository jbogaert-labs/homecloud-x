// What a set holds and how it reads (docs/workouts.md): the columns an exercise needs in a
// training, the unit of its weight, and a set as text.

import { fmt, t } from "../i18n";
import type { Kind, PlanLine, Progression, WeightUnit, WSet } from "./api";
import { type Profile, shown } from "./meer";

export type Column = "weight" | "reps" | "seconds" | "distance";
export const COLUMNS: readonly Column[] = ["weight", "reps", "seconds", "distance"];

/** The columns of one exercise in a training: those of its kind, every value one of its sets
 * holds (extra weight on a pull-up, the speed of a treadmill) and those the user asked for. */
export function columnsOf(kind: Kind, sets: readonly WSet[], extra: readonly Column[] = []): Record<Column, boolean> {
  const has = (c: Column) => extra.includes(c) || sets.some((s) => s[c] !== null && s[c] !== undefined);
  return {
    weight: kind === "weight" || has("weight"),
    reps: kind === "weight" || kind === "reps" || has("reps"),
    seconds: kind === "time" || has("seconds"),
    distance: kind === "distance" || has("distance"),
  };
}

/** The unit the sets of one exercise are in: that of its first set ("" = kg or lb). */
export function unitOf(sets: readonly Pick<WSet, "weight_unit">[]): WeightUnit {
  return sets[0]?.weight_unit ?? "";
}

/** The name of a unit: kg or lb for a mass (the profile says which), else the unit itself. */
export function unitName(unit: WeightUnit | undefined, profile: Profile["unit"]): string {
  return unit ? t(`workouts.weightUnits.${unit}`) : profile;
}

/** The heading above the weights of an exercise: "Gewicht (kg)", "Platen", "Snelheid (km/u)". */
export function weightHeading(unit: WeightUnit | undefined, profile: Profile["unit"]): string {
  if (unit === "plates") return t("workouts.sets.plates");
  if (unit === "kmh" || unit === "mph") return `${t("workouts.sets.speed")} (${unitName(unit, profile)})`;
  return `${t("workouts.sets.weight")} (${profile})`;
}

/** A weight as text in its own unit: "82,5 kg", "4 platen", "10 km/u". */
export function weightOf(s: Pick<WSet, "weight" | "weight_unit">, profile: Profile["unit"]): string {
  const w = s.weight ?? 0;
  if (s.weight_unit === "plates") return t("workouts.units.plates", { n: w });
  if (s.weight_unit === "kmh" || s.weight_unit === "mph") return t(`workouts.units.${s.weight_unit}`, { v: fmt.number(w) });
  return t(profile === "lb" ? "workouts.units.lb" : "workouts.units.kg", { v: fmt.number(Math.round((shown(w, profile) ?? 0) * 10) / 10) });
}

/** A set as text with every value it holds: "5 × 80", "12", "10 × 4 platen", "400 m · 90 s",
 * "3.000 m · 10 km/u". A kind other than a normal set follows between brackets. */
export function setText(s: WSet, profile: Profile["unit"]): string {
  const parts: string[] = [];
  const weight = s.weight ? weightOf(s, profile) : "";
  const speed = s.weight_unit === "kmh" || s.weight_unit === "mph";
  if (s.reps !== null && s.reps !== undefined) {
    // A mass stays short ("5 × 80"), plates name their unit, a speed stands on its own
    if (weight && !s.weight_unit) parts.push(`${s.reps} × ${fmt.number(shown(s.weight, profile) ?? 0)}`);
    else if (weight && !speed) parts.push(`${s.reps} × ${weight}`);
    else parts.push(String(s.reps));
  } else if (weight && !speed) parts.push(weight);
  if (s.distance !== null && s.distance !== undefined) parts.push(t("workouts.units.m", { v: fmt.number(s.distance) }));
  if (s.seconds !== null && s.seconds !== undefined) parts.push(t("workouts.units.s", { v: s.seconds }));
  if (weight && speed) parts.push(weight);
  const text = parts.join(" · ") || "–";
  return s.set_type ? `${text} (${t(`workouts.setTypes.${s.set_type}`)})` : text;
}

/** The lines of the plan for one exercise as text: "3 × 5", "2 × 10 (Opwarmen), 3 × 5". */
export function planText(lines: readonly PlanLine[]): string {
  return lines
    .map((p) => {
      const text = `${p.sets} × ${p.reps || "–"}`;
      return p.set_type ? `${text} (${t(`workouts.setTypes.${p.set_type}`)})` : text;
    })
    .join(", ");
}

/** A progression per number of weeks as text: "Elke 2 weken: +2,5 kg, +1 herhaling". */
export function weekText(p: Progression): string {
  const steps: string[] = [];
  if (p.weight_step) steps.push(t("workouts.routine.prog.kg", { v: fmt.number(p.weight_step) }));
  if (p.reps_step) steps.push(t("workouts.routine.prog.reps", { n: p.reps_step }));
  return t("workouts.routine.prog.week", { n: p.every ?? 1, steps: steps.join(", ") || "–" });
}
