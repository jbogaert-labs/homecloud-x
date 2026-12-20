import { describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import {
  diskPath,
  diskTone,
  flatten,
  layoutFits,
  lifeTone,
  mountStorages,
  poolTone,
  problemText,
  raidFits,
  SETUP_COMMANDS,
  usedShare,
  WRITE_COMMANDS,
  warningText,
} from "./format";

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

  it("de vdev-boom als rijen met diepte", () => {
    const leaf = (name: string) => ({ name, children: [] });
    const rows = flatten([{ name: "tank", children: [{ name: "mirror-0", children: [leaf("a"), leaf("b")] }] }]);
    expect(rows.map((r) => [r.v.name, r.depth])).toEqual([
      ["tank", 0],
      ["mirror-0", 1],
      ["a", 2],
      ["b", 2],
    ]);
    expect(new Set(rows.map((r) => r.path)).size).toBe(4);
  });

  it("een probleem van de controle als zin", async () => {
    resetI18nForTests("nl");
    await loadAreas(["notify"]);
    expect(problemText({ problem: "disk_worn", node: "pve1", item: "/dev/nvme0n1", value: "7" })).toBe(
      "Schijf /dev/nvme0n1 op pve1: nog 7% levensduur",
    );
    expect(problemText({ problem: "iets", node: "", item: "", value: "" })).toBe("iets");
  });

  it("fase B: welke opbouw past bij hoeveel schijven", () => {
    expect(raidFits("single", 1)).toBe(true);
    expect(raidFits("single", 2)).toBe(false);
    expect(raidFits("mirror", 1)).toBe(false);
    expect(raidFits("mirror", 3)).toBe(true);
    expect(raidFits("raid10", 4)).toBe(true);
    expect(raidFits("raid10", 5)).toBe(false);
    expect(raidFits("raidz2", 3)).toBe(false);
    expect(raidFits("raidz3", 5)).toBe(true);
  });

  it("fase B: opslag voor een mount point en de schrijfrol", () => {
    const s = [
      { storage: "a", active: true, content: ["rootdir", "images"] },
      { storage: "b", active: false, content: ["rootdir"] },
      { storage: "c", active: true, content: ["iso"] },
    ];
    expect(mountStorages(s).map((x) => x.storage)).toEqual(["a"]);
    expect(WRITE_COMMANDS).toContain("VM.Config.Disk");
    expect(WRITE_COMMANDS).not.toContain("Sys.PowerMgmt");
  });

  it("fase B: waarschuwingen in NL en EN", async () => {
    resetI18nForTests("nl");
    await loadAreas(["schijfbeheer"]);
    expect(warningText("pool_wipe")).toContain("verloren");
    expect(warningText("iets_nieuws")).toBe("iets_nieuws");
    resetI18nForTests("en");
    await loadAreas(["schijfbeheer"]);
    expect(warningText("grow_only")).toContain("cannot be undone");
  });

  it("fase C: opbouw van een nieuwe vdev en het pad van een schijf", () => {
    expect(layoutFits("single", 1)).toBe(true);
    expect(layoutFits("single", 2)).toBe(false);
    expect(layoutFits("mirror", 2)).toBe(true);
    expect(layoutFits("raidz2", 3)).toBe(false);
    expect(diskPath({ devpath: "/dev/sdb", by_id: "/dev/disk/by-id/ata-X" })).toBe("/dev/disk/by-id/ata-X");
    expect(diskPath({ devpath: "/dev/sdb", by_id: "" })).toBe("/dev/sdb");
  });

  it("fase C: elke waarschuwing van ClusterForge heeft een tekst", async () => {
    resetI18nForTests("nl");
    await loadAreas(["schijfbeheer"]);
    for (const w of ["add_permanent", "resilver", "special_permanent", "sync_disabled", "arc_large"]) {
      expect(warningText(w)).not.toBe(w);
    }
  });
});
