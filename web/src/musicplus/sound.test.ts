import { describe, expect, it } from "vitest";
import { continuous, fadeFactor, gainFactor } from "./sound";

describe("volume gelijktrekken", () => {
  it("rekent dB om naar een factor, nooit harder dan 1", () => {
    expect(gainFactor(-6, true)).toBeCloseTo(0.501, 2);
    expect(gainFactor(3, true)).toBe(1);
    expect(gainFactor(-6, false)).toBe(1);
    // zonder tag: het gemiddelde (-7 dB), zodat zo'n nummer niet ineens harder klinkt
    expect(gainFactor(null, true)).toBeCloseTo(0.447, 2);
  });
});

describe("overgang", () => {
  const a = { album_id: "x" };
  const b = { album_id: "y" };
  it("zacht uit aan het eind en zacht in aan het begin", () => {
    expect(fadeFactor(100, 200, 4, b, a, b)).toBe(1);
    expect(fadeFactor(198, 200, 4, undefined, a, b)).toBeCloseTo(0.5);
    expect(fadeFactor(1, 200, 4, b, a, undefined)).toBeCloseTo(0.25);
  });
  it("niet bij het eerste en laatste nummer, en niet binnen een album", () => {
    expect(fadeFactor(1, 200, 4, undefined, a, undefined)).toBe(1);
    expect(fadeFactor(199, 200, 4, undefined, a, { album_id: "x" })).toBe(1);
    expect(continuous(a, { album_id: "x" })).toBe(true);
    expect(continuous({ album_id: null }, { album_id: null })).toBe(false);
  });
  it("uit is uit", () => {
    expect(fadeFactor(199, 200, 0, b, a, b)).toBe(1);
  });
});
