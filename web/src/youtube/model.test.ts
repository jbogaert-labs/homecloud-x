import { describe, expect, it } from "vitest";
import { type ArtistData, batches, canLoad, FIRST, MAX_PAGES, nextWant, type Part, type Row, rowsOf, view } from "./model";

const part = (items: Row[], p: Partial<Part> = {}): Part => ({ items, pages: 1, more: false, error: null, ...p });
const rows: Row[] = [
  { id: "1", title: "Été 10", kind: "album", year: 2001 },
  { id: "2", title: "été 9", kind: "single", year: null },
  { id: "3", title: "Zee", kind: "album", year: 2010 },
];
const data: ArtistData = {
  id: "UC",
  title: "A",
  handle: null,
  channels: [],
  incomplete: false,
  releases: part(rows),
  playlists: part([{ id: "4", title: "Live", channel: "AVEVO" }], { pages: 3, more: true }),
  videos: null,
};

describe("artiestenpagina", () => {
  it("verdeelt de releases per soort", () => {
    expect(rowsOf(data, "album").map((r) => r.id)).toEqual(["1", "3"]);
    expect(rowsOf(data, "ep")).toEqual([]);
    expect(rowsOf(data, "playlist").map((r) => r.id)).toEqual(["4"]);
    expect(rowsOf(data, "video")).toEqual([]);
  });

  it("zoekt zonder accenten, ook op jaar en kanaal", () => {
    expect(view(rows, "ETE", "youtube").map((r) => r.id)).toEqual(["1", "2"]);
    expect(view(rows, "zee 2010", "youtube").map((r) => r.id)).toEqual(["3"]);
    expect(view(data.playlists.items, "vevo", "youtube")).toHaveLength(1);
  });

  it("sorteert, met een onbekend jaar altijd achteraan", () => {
    expect(view(rows, "", "title").map((r) => r.id)).toEqual(["2", "1", "3"]);
    expect(view(rows, "", "newest").map((r) => r.id)).toEqual(["3", "1", "2"]);
    expect(view(rows, "", "oldest").map((r) => r.id)).toEqual(["1", "3", "2"]);
    expect(rows.map((r) => r.id)).toEqual(["1", "2", "3"]);
  });

  it("vraagt alleen meer van het onderdeel dat verder laadt", () => {
    expect(nextWant(data, FIRST, "playlists", 1)).toEqual({ ...FIRST, playlists: 4 });
    expect(nextWant(data, FIRST, "videos", 1)).toEqual({ ...FIRST, videos: 1 });
    expect(nextWant(data, FIRST, "playlists", 999).playlists).toBe(MAX_PAGES);
    expect(canLoad(data.playlists)).toBe(true);
    expect(canLoad(data.releases)).toBe(false);
    expect(canLoad(part([], { more: true, pages: MAX_PAGES }))).toBe(false);
  });

  it("downloadt grote keuzes in delen", () => {
    expect(batches([1, 2, 3, 4, 5], 2)).toEqual([[1, 2], [3, 4], [5]]);
  });
});
