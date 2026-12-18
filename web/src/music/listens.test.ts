import { describe, expect, it, vi } from "vitest";
import { CAP_MS, ListenTracker, thresholdMs } from "./listens";

describe("thresholdMs (de regel van ListenBrainz)", () => {
  it("de helft, hooguit 4 minuten; korter dan 30 s telt nooit; zonder duur 4 minuten", () => {
    expect(thresholdMs(200_000)).toBe(100_000);
    expect(thresholdMs(600_000)).toBe(CAP_MS);
    expect(thresholdMs(29_000)).toBeNull();
    expect(thresholdMs(null)).toBe(CAP_MS);
    expect(thresholdMs(0)).toBe(CAP_MS);
  });
});

/** Speel van `from` tot `to` seconden in stapjes van 0,25 s. */
function play(t: ListenTracker, uid: string, from: number, to: number, duration: number, playing = true): void {
  for (let s = from; s <= to + 1e-9; s += 0.25) t.update(uid, s, duration, playing);
}

describe("ListenTracker", () => {
  it("meldt één keer, zodra de helft gespeeld is", () => {
    const report = vi.fn();
    const t = new ListenTracker(report);
    t.start("u1", "node-1", 200_000, new Date("2026-12-18T10:00:00Z"));
    play(t, "u1", 0, 99, 200);
    expect(report).not.toHaveBeenCalled();
    play(t, "u1", 99, 150, 200);
    expect(report).toHaveBeenCalledTimes(1);
    expect(report.mock.calls[0][0]).toBe("node-1");
    expect(report.mock.calls[0][1]).toBeGreaterThanOrEqual(100_000);
    expect(report.mock.calls[0][2]).toBe("2026-12-18T10:00:00.000Z");
  });

  it("vooruitspoelen en pauze tellen niet mee", () => {
    const report = vi.fn();
    const t = new ListenTracker(report);
    t.start("u1", "n", 200_000);
    play(t, "u1", 0, 10, 200);
    t.update("u1", 150, 200, true); // gezocht naar 2:30
    play(t, "u1", 150, 190, 200);
    expect(t.played).toBeLessThan(60_000);
    play(t, "u1", 190, 199, 200, false); // gepauzeerd
    expect(report).not.toHaveBeenCalled();
  });

  it("een ander nummer telt niet voor dit nummer; opnieuw van voren is een nieuwe keer", () => {
    const report = vi.fn();
    const t = new ListenTracker(report);
    t.start("u1", "n", 60_000);
    play(t, "u2", 0, 59, 60);
    expect(t.played).toBe(0);
    play(t, "u1", 0, 31, 60);
    expect(report).toHaveBeenCalledTimes(1);
    play(t, "u1", 31, 59, 60);
    t.update("u1", 0, 60, true); // herhaling
    play(t, "u1", 0, 31, 60);
    expect(report).toHaveBeenCalledTimes(2);
  });

  it("een nummer van minder dan 30 s meldt nooit", () => {
    const report = vi.fn();
    const t = new ListenTracker(report);
    t.start("u1", "n", 20_000);
    play(t, "u1", 0, 20, 20);
    expect(report).not.toHaveBeenCalled();
  });
});
