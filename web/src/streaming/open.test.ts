import { describe, expect, it } from "vitest";
import type { Service } from "./api";
import { groups, hue, initials, noteOf, openMode, playerHeight, serviceName } from "./open";

const svc = (over: Partial<Service>): Service => ({
  id: "x",
  name: "X",
  kind: "video",
  web: "https://x.example",
  mode: "window",
  android: "",
  android_tv: "",
  embeds_links: false,
  note: "nl",
  note_en: "en",
  custom: false,
  ...over,
});

describe("streaming", () => {
  it("kiest hoe een dienst opent", () => {
    expect(openMode(svc({ mode: "window" }), {})).toBe("window");
    expect(openMode(svc({ mode: "frame" }), {})).toBe("frame");
    expect(openMode(svc({ id: "stremio", mode: "probe" }), {})).toBe("wait");
    expect(openMode(svc({ id: "stremio", mode: "probe" }), { stremio: true })).toBe("frame");
    expect(openMode(svc({ id: "stremio", mode: "probe" }), { stremio: false })).toBe("window");
  });

  it("uitleg in de taal, groepen per soort", () => {
    expect(noteOf(svc({}), "en")).toBe("en");
    expect(noteOf(svc({ note_en: "" }), "en")).toBe("nl");
    const g = groups([svc({ id: "a" }), svc({ id: "b", kind: "music" })]);
    expect(g.video.map((s) => s.id)).toEqual(["a"]);
    expect(g.music.map((s) => s.id)).toEqual(["b"]);
  });

  it("hoogte van een speler", () => {
    expect(playerHeight({ height: 152, video: false }, 800)).toBe(152);
    expect(playerHeight({ height: 360, video: true }, 640)).toBe(360);
    expect(playerHeight({ height: 360, video: true }, 4000)).toBe(720);
    expect(playerHeight({ height: 360, video: true }, 0)).toBe(360);
  });

  it("tegels", () => {
    expect(initials("Prime Video")).toBe("PV");
    expect(initials("Disney+")).toBe("DI");
    expect(initials("Netflix")).toBe("NE");
    expect(hue("Netflix")).toBe(hue("Netflix"));
    expect(serviceName("applemusic")).toBe("Apple Music");
  });
});
