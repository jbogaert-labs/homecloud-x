// Songteksten (plugin songteksten): de regel die nu speelt, en één vraag per nummer.

import { afterEach, describe, expect, it, vi } from "vitest";

const request = vi.hoisted(() => vi.fn());
vi.mock("../api", () => ({ api: { request } }));

import {
  activeLine,
  clearLyricsCache,
  getLyrics,
  type LyricLine,
} from "./lyrics";

const lines: LyricLine[] = [
  { ms: 1000, text: "een" },
  { ms: 5000, text: "twee" },
  { ms: 5000, text: "twee bis" },
  { ms: 9000, text: "drie" },
];

describe("activeLine", () => {
  it("geeft -1 voor de eerste regel", () => {
    expect(activeLine(lines, 0)).toBe(-1);
    expect(activeLine(lines, 0.999)).toBe(-1);
  });
  it("geeft de laatste regel die al begon", () => {
    expect(activeLine(lines, 1)).toBe(0);
    expect(activeLine(lines, 4.9)).toBe(0);
    expect(activeLine(lines, 5)).toBe(2);
    expect(activeLine(lines, 8.99)).toBe(2);
    expect(activeLine(lines, 300)).toBe(3);
  });
  it("zonder tijden of zonder regels: -1", () => {
    expect(activeLine([{ ms: null, text: "a" }], 10)).toBe(-1);
    expect(activeLine([], 10)).toBe(-1);
  });
});

describe("getLyrics", () => {
  afterEach(() => {
    request.mockReset();
    clearLyricsCache();
  });

  it("vraagt elk nummer één keer", async () => {
    request.mockResolvedValue({ source: "file", synced: true, lines });
    await getLyrics("n1");
    await getLyrics("n1");
    expect(request).toHaveBeenCalledTimes(1);
    expect(request).toHaveBeenCalledWith("GET", "/api/v1/media/lyrics/n1");
  });

  it("een fout blijft niet hangen", async () => {
    request.mockRejectedValueOnce(new Error("weg"));
    await expect(getLyrics("n2")).rejects.toThrow("weg");
    request.mockResolvedValue({ source: null, synced: false, lines: [] });
    await expect(getLyrics("n2")).resolves.toEqual({
      source: null,
      synced: false,
      lines: [],
    });
    expect(request).toHaveBeenCalledTimes(2);
  });
});
