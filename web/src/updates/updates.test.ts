import { beforeEach, describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { statusText } from "./UpdatesTab";

describe("Over & updates: de tekst bij de laatste update", () => {
  beforeEach(async () => {
    resetI18nForTests("nl");
    await loadAreas(["updates"]);
  });

  it("geen update: niets", () => {
    expect(statusText({ running: false, status: null })).toBeNull();
  });

  it("aanvraag nog niet opgepikt: wachten", () => {
    expect(statusText({ running: true, status: { state: "gelukt", naar: "v1.0.0" } })).toContain("Wacht");
  });

  it("bezig met een stap, gelukt, teruggerold", () => {
    expect(statusText({ running: true, status: { state: "bezig", stap: "backup" } })).toBe("Bezig: back-up maken");
    expect(statusText({ running: false, status: { state: "gelukt", naar: "v1.0.0" } })).toBe("Gelukt: v1.0.0");
    expect(statusText({ running: false, status: { state: "teruggerold", van: "abcdef123456" } })).toContain("abcdef1");
  });
});

describe("Over & updates: de release voor ClusterForge", () => {
  const r = (tag: string) => ({ tag, name: tag, notes: "", published_at: null, url: "", prerelease: false, newer: false, branch: "main" });
  it("de nieuwste nieuwere, anders de nieuwste, anders niets", async () => {
    const { cfTarget } = await import("./UpdatesTab");
    expect(cfTarget({ latest: r("v2.0.0"), releases: [r("v2.0.0"), r("v1.0.0")] })?.tag).toBe("v2.0.0");
    expect(cfTarget({ latest: null, releases: [r("v1.0.0")] })?.tag).toBe("v1.0.0");
    expect(cfTarget({ latest: null, releases: [] })).toBeNull();
    expect(cfTarget(null)).toBeNull();
  });
});

describe("Over & updates: changelog sinds deze versie en het live logboek", () => {
  const r = (tag: string, newer: boolean) => ({ tag, name: tag, notes: "", published_at: null, url: "", prerelease: false, newer, branch: "main" });
  it("alleen nieuwere releases, oudste eerst", async () => {
    const { changesSince } = await import("./UpdatesTab");
    const list = changesSince({ releases: [r("v1.2.0", true), r("v1.1.0", true), r("v1.0.0", false)] });
    expect(list.map((x) => x.tag)).toEqual(["v1.1.0", "v1.2.0"]);
    expect(changesSince(null)).toEqual([]);
  });

  it("regels toevoegen, nieuw logboek vervangt, hooguit max regels", async () => {
    const { appendLog } = await import("./UpdatesTab");
    expect(appendLog(["a"], { lines: ["b"], reset: false })).toEqual(["a", "b"]);
    expect(appendLog(["a"], { lines: ["x"], reset: true })).toEqual(["x"]);
    const same = ["a"];
    expect(appendLog(same, { lines: [], reset: false })).toBe(same);
    expect(appendLog(["a", "b"], { lines: ["c"], reset: false }, 2)).toEqual(["b", "c"]);
  });
});
