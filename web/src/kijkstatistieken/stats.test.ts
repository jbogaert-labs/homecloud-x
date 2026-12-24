import { describe, expect, it } from "vitest";
import { asked, daily, MODES, type Stats, weekdayName } from "./stats";

describe("watch statistics", () => {
  it("asks for a known period only", () => {
    expect(asked(null, null)).toBe("days=30");
    expect(asked("7", "u1")).toBe("days=7&user=u1");
    expect(asked("; drop", null)).toBe("days=30");
  });

  it("gives every day all the ways of playing", () => {
    const day = { day: "2026-12-01", direct: 1.5, remux: 0, transcode: 0 };
    const r = daily({ unit: "day", days: [day, { ...day, day: "2026-12-02" }] } as Stats);
    expect(r.rows).toHaveLength(2 * MODES.length);
    expect(new Set(r.rows.map((x) => x.series)).size).toBe(MODES.length);
    expect(r.rows[0]).toMatchObject({ key: "2026-12-01", value: 1.5 });
  });

  it("starts the week on Monday", () => {
    expect(weekdayName(0)).toMatch(/^(ma|Mon)$/);
    expect(weekdayName(6)).toMatch(/^(zo|Sun)$/);
  });
});
