import { describe, expect, it } from "vitest";
import {
  decades,
  filterHref,
  filtersFor,
  filtersKey,
  hasFilters,
  minutesUntil,
  parseFilters,
  randomEpisode,
} from "./discover";
import { parseSort, sortsFor } from "./library";
import type { Card } from "./types";

const q = (o: Record<string, string>) => (name: string) => o[name] ?? null;

describe("filters (zoals Plex)", () => {
  it("leest de filters uit de query en negeert wat niet klopt", () => {
    expect(parseFilters(q({ genre: " Drama ", watched: "unwatched", decade: "1990" }))).toEqual({
      genre: "Drama",
      watched: "unwatched",
      decade: 1990,
    });
    expect(parseFilters(q({ watched: "half", decade: "1995", person: "  " }))).toEqual({});
    expect(parseFilters(q({ decade: "abc" }))).toEqual({});
  });

  it("weet of er filters zijn en geeft een sleutel", () => {
    expect(hasFilters({})).toBe(false);
    expect(hasFilters({ decade: 2000 })).toBe(true);
    expect(filtersKey({ genre: "A", decade: 2000 })).toBe("A|||2000");
    expect(filtersKey({})).not.toBe(filtersKey({ person: "B" }));
  });

  it("maakt een link met één filter", () => {
    expect(filterHref("lib 1", { genre: "Sci-Fi & Fantasy" })).toBe(
      "/media/bibliotheek/lib%201?genre=Sci-Fi+%26+Fantasy",
    );
    expect(filterHref("x", { person: "Tom Hanks" })).toBe("/media/bibliotheek/x?person=Tom+Hanks");
  });

  it("decennia van nu terug tot 1920", () => {
    const d = decades(new Date(2026, 5, 1));
    expect(d[0]).toBe(2020);
    expect(d.at(-1)).toBe(1920);
  });

  it("filters en score alleen bij films en series", () => {
    expect(filtersFor("movies")).toBe(true);
    expect(filtersFor("videos")).toBe(false);
    expect(sortsFor("movies")).toContain("rating");
    expect(sortsFor("videos")).not.toContain("rating");
    expect(parseSort("random")).toBe("random");
  });
});

describe("Verras me en willekeurige aflevering", () => {
  it("minuten tot een tijdstip, ook na middernacht", () => {
    const now = new Date(2026, 11, 19, 20, 30);
    expect(minutesUntil("23:00", now)).toBe(150);
    expect(minutesUntil("01:00", now)).toBe(270);
    expect(minutesUntil("25:00", now)).toBeNull();
    expect(minutesUntil("", now)).toBeNull();
  });

  const card = (id: string, watched: boolean): Card => ({
    node_id: id,
    library_id: "l",
    title: id,
    year: null,
    kind: "episode",
    poster: null,
    progress: null,
    watched,
  });

  it("kiest het liefst een aflevering die je nog niet zag", () => {
    const cards = [card("a", true), card("b", false), card("c", true)];
    expect(randomEpisode(cards, () => 0.99)?.node_id).toBe("b");
    expect(randomEpisode([card("a", true)], () => 0.5)?.node_id).toBe("a");
    expect(randomEpisode([], () => 0)).toBeNull();
  });
});
