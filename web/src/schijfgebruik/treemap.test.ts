import { describe, expect, it } from "vitest";
import { layout, split, squarify, type Usage } from "./treemap";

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

  const item = (name: string, size: number, children?: Usage[]): Usage => ({
    name,
    kind: children ? "dir" : "file",
    size,
    files: 1,
    children,
  });

  it("puts what is in a folder inside its block, as deep as it goes", () => {
    const deep = item("deep", 300, [item("x.bin", 200), item("y.bin", 100)]);
    const photos = item("photos", 600, [deep, item("a.jpg", 250), item("tiny.txt", 0)]);
    const { blocks, rest } = layout([photos, item("film.mkv", 300)], 100, box);
    expect(blocks.map((b) => b.item.name)).toEqual(["photos", "deep", "x.bin", "y.bin", "a.jpg", "film.mkv"]);
    expect(rest).not.toBeNull();
    const at = (name: string) => blocks.find((b) => b.item.name === name) as (typeof blocks)[number];
    expect(at("x.bin").trail.map((u) => u.name)).toEqual(["photos", "deep"]);
    expect(at("photos").open && at("deep").open).toBe(true);
    expect(at("photos").head).toBeGreaterThan(0);
    // Every block lies inside the block of the folder it is in, below the strip with the name
    for (const b of blocks) {
      const parent = b.trail.at(-1);
      if (!parent) continue;
      const p = at(parent.name);
      expect(b.rect.x).toBeGreaterThanOrEqual(p.rect.x);
      expect(b.rect.y).toBeGreaterThanOrEqual(p.rect.y + p.head);
      expect(b.rect.x + b.rect.w).toBeLessThanOrEqual(p.rect.x + p.rect.w + 1e-6);
      expect(b.rect.y + b.rect.h).toBeLessThanOrEqual(p.rect.y + p.rect.h + 1e-6);
    }
    // The area inside a folder is to scale with what is in it
    const share = (name: string) => at(name).rect.w * at(name).rect.h;
    expect(share("x.bin") / share("y.bin")).toBeCloseTo(2, 3);
  });

  it("leaves out what is too small to see and survives nothing", () => {
    const many = (size: number) => Array.from({ length: 500 }, (_, i) => item(`f${i}`, size));
    const { blocks, rest } = layout([item("big", 1_000_000, many(1)), ...many(100)], 0, box);
    expect(blocks.map((b) => b.item.name)).toEqual(["big"]);
    expect(rest).not.toBeNull();
    expect(layout([], 0, box)).toEqual({ blocks: [], rest: null });
    expect(layout([item("a", 5)], 0, { x: 0, y: 0, w: 0, h: 400 })).toEqual({ blocks: [], rest: null });
  });
});
