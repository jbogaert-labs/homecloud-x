import { describe, expect, it } from "vitest";
import { KEYWORDS_EN } from "./keywords.en";
import { TOOLS } from "./registry";

describe("English search words of the tools", () => {
  it("only name tools that exist", () => {
    const ids = new Set(TOOLS.map((d) => d.id));
    expect(Object.keys(KEYWORDS_EN).filter((id) => !ids.has(id))).toEqual([]);
  });

  it("are part of the words a search looks at", () => {
    const image = TOOLS.find((d) => d.id === "image");
    expect(image?.keywords).toContain("afbeelding");
    expect(image?.keywords).toContain("resize");
  });
});
