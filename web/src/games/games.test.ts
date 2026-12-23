import { describe, expect, it } from "vitest";
import { type Game, gameHref, matching, playable, systemLabel } from "./GamesPage";

const game = (name: string, dir = true): Game => ({
  id: name,
  name,
  dir,
  size: 1,
  files: 1,
  modified_at: null,
  cover: null,
});

describe("Games", () => {
  it("een map opent zichzelf, een los bestand de map van de bibliotheek", () => {
    expect(gameHref({ root_id: "root" }, { id: "zelda", dir: true })).toBe("/map/zelda");
    expect(gameHref({ root_id: "root" }, { id: "tetris", dir: false })).toBe("/map/root");
  });
  it("zoeken zonder hoofdletters en accenten", () => {
    const all = [game("Pokémon Rood"), game("Zelda"), game("tetris.nes", false)];
    expect(matching(all, "pokemon").map((g) => g.name)).toEqual(["Pokémon Rood"]);
    expect(matching(all, "  ").length).toBe(3);
  });
});

describe("Emulators op de pagina Games", () => {
  it("spelen alleen met de plugin aan en een bekende ROM", () => {
    expect(playable({ system: "gba" }, true)).toBe(true);
    expect(playable({ system: "gba" }, false)).toBe(false);
    expect(playable({ system: null }, true)).toBe(false);
    expect(playable({}, true)).toBe(false);
  });
  it("korte namen van systemen, onbekend blijft zichzelf", () => {
    expect(systemLabel("psp")).toBe("PSP");
    expect(systemLabel("segaMD")).toBe("Mega Drive");
    expect(systemLabel("iets")).toBe("iets");
  });
});
