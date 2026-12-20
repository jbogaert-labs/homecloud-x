import { describe, expect, it } from "vitest";
import { diskTone, lifeTone, poolTone, SETUP_COMMANDS, usedShare } from "./format";

describe("schijfbeheer", () => {
  it("SMART-gezondheid naar een kleur", () => {
    expect(diskTone("PASSED")).toBe("ok");
    expect(diskTone("ok")).toBe("ok");
    expect(diskTone("UNKNOWN")).toBe("degraded");
    expect(diskTone("")).toBe("degraded");
    expect(diskTone("FAILED")).toBe("down");
  });

  it("levensduur van een SSD", () => {
    expect(lifeTone(null)).toBeNull();
    expect(lifeTone(97)).toBe("ok");
    expect(lifeTone(29)).toBe("degraded");
    expect(lifeTone(9)).toBe("down");
  });

  it("toestand van een pool", () => {
    expect(poolTone("ONLINE")).toBe("ok");
    expect(poolTone("DEGRADED")).toBe("degraded");
    expect(poolTone("FAULTED")).toBe("down");
    expect(poolTone("UNAVAIL")).toBe("down");
  });

  it("deel gebruikt", () => {
    expect(usedShare(25, 100)).toBe(0.25);
    expect(usedShare(null, 100)).toBeNull();
    expect(usedShare(5, 0)).toBeNull();
    expect(usedShare(200, 100)).toBe(1);
  });

  it("de token mag alleen kijken", () => {
    expect(SETUP_COMMANDS).toContain("Sys.Audit VM.Audit Datastore.Audit");
    expect(SETUP_COMMANDS).not.toMatch(/Sys\.Modify|VM\.Config|Datastore\.Allocate/);
  });
});
