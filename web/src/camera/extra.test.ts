import { describe, expect, it } from "vitest";
import { hasExtra } from "./api";
import { catchUp, codecOf, headEnd } from "./live";
import { cellAt, moved, withCell } from "./mask";

const text = (s: string) => [...s].map((c) => c.charCodeAt(0));
const box = (name: string, body: number[]) => [0, 0, 0, body.length + 8, ...text(name), ...body];

describe("smooth live view", () => {
  it("reads the codec from the head of the mp4", () => {
    expect(codecOf(new Uint8Array(box("moov", box("avcC", [1, 0x64, 0x00, 0x1f, 0xff]))))).toBe("avc1.64001f");
    // Main profile, level 5.0, as ffmpeg writes it for a 4K camera
    const hevc = [1, 0x01, 0x60, 0, 0, 0, 0x90, 0, 0, 0, 0, 0, 150, 0xf0];
    expect(codecOf(new Uint8Array(box("hev1", box("hvcC", hevc))))).toBe("hev1.1.6.L150.90");
    expect(codecOf(new Uint8Array(box("moov", text("mjpg"))))).toBeNull();
  });

  it("waits for the whole head", () => {
    const head = [...box("ftyp", [1, 2]), ...box("moov", [3, 4, 5])];
    expect(headEnd(new Uint8Array(head))).toBe(-1);
    expect(headEnd(new Uint8Array(head.slice(0, 15)))).toBe(-1);
    expect(headEnd(new Uint8Array([...head, ...box("moof", [])]))).toBe(head.length);
  });

  it("stays close to now", () => {
    expect([0.4, 2, 9].map(catchUp)).toEqual(["normal", "faster", "jump"]);
  });

  it("only offers what the recorder knows", () => {
    expect([undefined, "1.2.0", "1.3.0", "1.10.1", "2.0.0"].map(hasExtra)).toEqual([false, false, true, true, true]);
  });
});

describe("masks", () => {
  it("finds the cell and stops at the edges", () => {
    expect(cellAt(0, 0)).toBe(0);
    expect(cellAt(0.999, 0.999)).toBe(143);
    expect(cellAt(1, 0.5)).toBeNull();
    expect(cellAt(-0.01, 0.5)).toBeNull();
    expect(moved(0, "ArrowLeft")).toBe(0);
    expect(moved(15, "ArrowRight")).toBe(15);
    expect(moved(0, "ArrowDown")).toBe(16);
    expect(moved(140, "ArrowDown")).toBe(140);
    expect(moved(3, "a")).toBeNull();
  });

  it("adds and removes in order", () => {
    const cells = [2, 9];
    expect(withCell(cells, 5, true)).toEqual([2, 5, 9]);
    expect(withCell(cells, 2, false)).toEqual([9]);
    expect(withCell(cells, 2, true)).toBe(cells);
  });
});
