import { describe, expect, it } from "vitest";
import { fraction, nextSpeed, remaining, shouldSave, startAt } from "./progress";

describe("podcasts progress", () => {
  it("bewaart alleen als de plek echt veranderde", () => {
    expect(shouldSave(100, 98, false, 0)).toBe(false);
    expect(shouldSave(100, 90, false, 0)).toBe(true);
    expect(shouldSave(100, 90, true, 3)).toBe(false);
    expect(shouldSave(100, 80, true, 15)).toBe(true);
    expect(shouldSave(10, null, true, 20)).toBe(true);
  });
  it("begint vooraan vlak voor het einde", () => {
    expect(startAt(0, 100)).toBe(0);
    expect(startAt(50, 100)).toBe(50);
    expect(startAt(95, 100)).toBe(0);
    expect(startAt(50, null)).toBe(50);
  });
  it("rekent wat er over is", () => {
    expect(remaining(30, 90)).toBe(60);
    expect(remaining(30, null)).toBeNull();
    expect(fraction(30, 60, false)).toBe(0.5);
    expect(fraction(0, 60, true)).toBe(1);
    expect(fraction(30, null, false)).toBe(0);
  });
  it("draait de snelheden rond", () => {
    expect(nextSpeed(1)).toBe(1.2);
    expect(nextSpeed(2)).toBe(0.8);
    expect(nextSpeed(1.3)).toBe(0.8);
  });
});
