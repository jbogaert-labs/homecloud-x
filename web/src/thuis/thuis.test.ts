import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { formValues, type LogEntry, logFiles, logText, reminderTitle, SECTIONS } from "./api";
import { isLow } from "./Voertuigen";

const log = (data: Record<string, unknown>): LogEntry => ({ id: "1", item_id: "2", kind: "onderhoud", at: "2026-01-01", value: null, data, source: null });

describe("Thuis, voertuigen", () => {
  beforeAll(async () => {
    resetI18nForTests("en");
    await loadAreas(["thuis"]);
  });

  it("toont vaste herinneringen in de taal van de app, eigen zoals ze zijn", () => {
    expect(reminderTitle({ key: "keuring", title: "Keuring Golf" })).toBe("Inspection Golf");
    expect(reminderTitle({ key: "onderhoud_km", title: "Onderhoud Golf (± 120.000 km)" })).toBe("Service Golf (± 120.000 km)");
    expect(reminderTitle({ key: "taak", title: "Onderhoud ketel" })).toBe("Onderhoud ketel");
    expect(reminderTitle({ key: null, title: "Keuring lift" })).toBe("Keuring lift");
  });

  it("houdt bijlagen uit de tekst van een log", () => {
    const x = log({ km: 1200, bestanden: ["a", "b"], node: "c" });
    expect(logText(x)).not.toMatch(/a,b|node/);
    expect(logText(x, ["km"])).toBe("");
    expect(logFiles(x)).toEqual(["a", "b"]);
    expect(logFiles(log({}))).toEqual([]);
  });

  it("laadt standaard tot hetzelfde peil", () => {
    expect(formValues(SECTIONS.voertuigen.logs.laad, {}).peil).toBe(true);
    expect(formValues(SECTIONS.voertuigen.logs.laad, { peil: false }).peil).toBe(false);
  });

  it("waarschuwt pas als er een minimum is", () => {
    expect(isLow({ data: { aantal: 1 } })).toBe(false);
    expect(isLow({ data: { aantal: 2, minimum: 2 } })).toBe(true);
    expect(isLow({ data: { minimum: 0 } })).toBe(true);
  });
});
