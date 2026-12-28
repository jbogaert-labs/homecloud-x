import { describe, expect, it } from "vitest";
import { bmi, bmr, platesFor, shown, stored, waistCm, waistToHeight } from "./meer";

describe("Workouts: eenheden en rekenhulp", () => {
  it("kg en lb heen en terug", () => {
    expect(shown(100, "kg")).toBe(100);
    expect(shown(100, "lb")).toBe(220.5);
    expect(stored(225, "lb")).toBeCloseTo(102.058, 2);
    expect(stored(null, "lb")).toBeNull();
  });

  it("schijven per kant", () => {
    expect(platesFor(100, 20, [25, 20, 15, 10, 5, 2.5, 1.25])).toEqual({ per: [25, 15], rest: 0 });
    expect(platesFor(62.5, 20, [20, 10, 5, 2.5, 1.25])).toEqual({ per: [20, 1.25], rest: 0 });
    expect(platesFor(21, 20, [20, 10, 5, 2.5, 1.25])).toEqual({ per: [], rest: 1 });
    expect(platesFor(20, 20, [20])).toEqual({ per: [], rest: 0 });
  });

  it("BMI en verbruik in rust", () => {
    expect(bmi(80, 180)).toBe(24.7);
    expect(bmr(80, 180, 30, "m")).toBe(1780);
    expect(bmr(60, 165, 30, "v")).toBe(1320);
  });

  it("finds the waist among the measurements, and the waist-to-height ratio", () => {
    const value = (v: number) => ({ id: "v", day: "2026-12-01", time: "", value: v, note: "" });
    const cat = (name: string, unit: string, values: number[]) => ({ name, unit, values: values.map(value) });
    expect(waistCm([cat("Borst", "cm", [100]), cat("Taille", "cm", [86, 84])])).toBe(84);
    expect(waistCm([cat("Waist", "in", [33])])).toBe(83.8);
    // A ratio under the same name, another unit and a kind without values are no waist
    expect(waistCm([cat("Taille-heup", "", [0.85]), cat("Taille", "%", [84]), cat("Taille", "cm", [])])).toBeNull();
    expect(waistToHeight(84, 180)).toEqual({ ratio: 0.47, band: "healthy" });
    expect(waistToHeight(70, 180).band).toBe("low");
    expect(waistToHeight(95, 180).band).toBe("raised");
    expect(waistToHeight(110, 180).band).toBe("high");
  });
});
