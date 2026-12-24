import { describe, expect, it } from "vitest";
import { split, squarify } from "./treemap";

const box = { x: 10, y: 20, w: 600, h: 400 };

describe("the treemap", () => {
  it("fills the box, each block as large as its share", () => {
    const values = [6, 6, 4, 3, 2, 2, 1];
    const rects = squarify(values, box);
    rects.forEach((r, i) => {
      expect(r.w * r.h).toBeCloseTo((values[i] / 24) * 600 * 400, 3);
      expect(r.x).toBeGreaterThanOrEqual(10 - 1e-6);
      expect(r.x + r.w).toBeLessThanOrEqual(610 + 1e-6);
      expect(r.y + r.h).toBeLessThanOrEqual(420 + 1e-6);
    });
    // The example of the paper: no block is longer than about 3 to 1
    expect(Math.max(...rects.map((r) => Math.max(r.w / r.h, r.h / r.w)))).toBeLessThan(3.1);
  });

  it("survives empty input", () => {
    expect(squarify([], box)).toEqual([]);
    expect(squarify([0, 0], box).every((r) => r.w === 0)).toBe(true);
    expect(squarify([1, 0], box)[0]).toMatchObject({ w: 600, h: 400 });
  });

  it("puts what is too small together", () => {
    const item = (name: string, size: number, versions = 0) => ({ name, kind: "file", size, versions, files: 1 });
    const [shown, rest] = split([item("a", 900, 60), item("b", 1), item("c", 0)], 1000);
    expect(shown.map((u) => u.name)).toEqual(["a"]);
    expect(rest).toBe(40);
  });
});
