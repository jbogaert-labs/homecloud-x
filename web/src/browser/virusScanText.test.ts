// De uitslag van een virusscan als zin: een fout toont de reden en of er nog een poging komt.
import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { scanText } from "./VirusScan";

beforeAll(async () => {
  resetI18nForTests("nl");
  await loadAreas(["common", "browser"]);
});

describe("scanText", () => {
  it("een fout met een volgende poging toont de reden en wanneer", () => {
    const s = scanText({ status: "fout", signature: "COMMAND READ TIMED OUT", scanned_at: null, retry_at: "2026-12-23T10:00:00Z" });
    expect(s).toContain("COMMAND READ TIMED OUT");
    expect(s).toContain("Nieuwe poging");
  });

  it("een opgegeven fout en een ontbrekend bestand", () => {
    const s = scanText({ status: "fout", signature: "missing", scanned_at: null, retry_at: null });
    expect(s).toContain("ontbreekt op de server");
    expect(s).toContain("opgegeven");
  });

  it("te groot voor de scanner zelf is anders dan te groot voor de instelling", () => {
    const own = scanText({ status: "te_groot", signature: null, scanned_at: null });
    const clamd = scanText({ status: "te_groot", signature: "clamd", scanned_at: null });
    expect(own).not.toBe(clamd);
    expect(clamd).toContain("grens van de scanner");
  });
});
