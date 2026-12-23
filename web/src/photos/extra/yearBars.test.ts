import { describe, expect, it } from "vitest";
import { monthBars } from "./yearBars";

describe("monthBars", () => {
  it("geeft twaalf maanden, ook zonder foto's, met de hoogste als piek", () => {
    const bars = monthBars(
      2023,
      [
        { key: "2023-07", count: 10 },
        { key: "2023-12", count: 5 },
      ],
      "nl",
    );
    expect(bars).toHaveLength(12);
    expect(bars[0]).toMatchObject({ month: "2023-01", count: 0, share: 0, peak: false });
    expect(bars[6]).toMatchObject({ month: "2023-07", count: 10, share: 1, peak: true });
    expect(bars[11]).toMatchObject({ count: 5, share: 0.5, peak: false });
  });
  it("alleen de eerste van gelijke maanden is de piek", () => {
    const bars = monthBars(
      2024,
      [
        { key: "2024-01", count: 3 },
        { key: "2024-02", count: 3 },
      ],
      "en",
    );
    expect(bars.filter((b) => b.peak).map((b) => b.month)).toEqual(["2024-01"]);
  });
  it("een leeg jaar heeft geen piek", () => {
    expect(monthBars(2020, [], "nl").some((b) => b.peak)).toBe(false);
  });
});
