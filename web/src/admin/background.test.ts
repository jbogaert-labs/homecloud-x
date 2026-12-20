import { describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { type BackgroundRound, roundName, roundState } from "./BackgroundBlock";

describe("achtergrondwerk op /beheer (punt 55)", () => {
  it("bekende rondes in gewone taal, de rest zoals ze heten", async () => {
    resetI18nForTests("nl");
    await loadAreas(["admin"]);
    expect(roundName("agenda-herinneringen")).toBe("Herinneringen bij afspraken");
    expect(roundName("iets-nieuws")).toBe("iets-nieuws");
  });

  it("a cancelled round shows as stopped, not as failed", async () => {
    resetI18nForTests("nl");
    await loadAreas(["admin"]);
    const base: BackgroundRound = { name: "downloader", node: "n1", started_at: "2026-12-19T08:20:00Z", seconds: 3600, error: null };
    expect(roundState({ ...base, stopped: true })).toEqual({ text: "gestopt door een update of herstart (geen fout)", className: "" });
    expect(roundState({ ...base, error: "RuntimeError: stuk" }).className).toBe("down");
    expect(roundState(base).className).toBe("up");
  });
});
