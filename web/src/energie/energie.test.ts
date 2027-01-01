import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { balance, candidates, type Sensor, sensorLabel, type Snapshot, STALE_MS, viewOf, watt } from "./api";

const T0 = 1_800_000_000_000;
const reading = (state: "ok" | "oud" | "geen_waarde", value: number | null) => ({ entity_id: "sensor.x", state, value, at: "2027-01-01T12:03:00+00:00", age_s: 2 });
const snap = (over: Partial<Snapshot> = {}): Snapshot => ({
  status: "ok",
  at: "2027-01-01T12:00:00+00:00",
  max_leeftijd_s: 300,
  zon_w: 3200,
  afname_w: 0,
  injectie_w: 2140,
  huis_w: 1060,
  readings: { zon_vermogen: reading("ok", 3200), afname_vermogen: reading("ok", 0), injectie_vermogen: reading("ok", 2140) },
  ...over,
});
const sensor = (entity_id: string, kind: Sensor["kind"], value: number | null, unit: string, name = entity_id): Sensor => ({
  entity_id,
  name,
  kind,
  state: value === null ? "unavailable" : String(value),
  value,
  unit,
  device_class: "",
  state_class: "",
  at: null,
  age_s: null,
});

describe("Energie, het beeld van nu", () => {
  beforeAll(async () => {
    resetI18nForTests("nl");
    await loadAreas(["energie"]);
  });

  it("toont de cijfers van een vers antwoord", () => {
    const v = viewOf(snap(), T0, false, T0 + 4000);
    expect(v).toMatchObject({ live: true, reason: "ok", zon: 3200, huis: 1060, afname: 0, injectie: 2140, problems: [] });
  });

  it("toont geen enkel cijfer als de server niet antwoordt, ook niet het vorige", () => {
    const v = viewOf(snap(), T0, true, T0 + 1000);
    expect(v).toMatchObject({ live: false, reason: "server", zon: null, huis: null, afname: null, injectie: null });
  });

  it("haalt een antwoord dat niet ververst wordt vanzelf van het scherm", () => {
    expect(viewOf(snap(), T0, false, T0 + STALE_MS).live).toBe(true);
    expect(viewOf(snap(), T0, false, T0 + STALE_MS + 1)).toMatchObject({ live: false, reason: "verlopen", huis: null });
    expect(viewOf(null, 0, false, T0)).toMatchObject({ live: false, reason: "laden" });
  });

  it("toont geen cijfers als Home Assistant onbereikbaar is of er niets is ingesteld", () => {
    for (const status of ["onbereikbaar", "niet_ingesteld", "geen_sensoren"] as const) {
      const v = viewOf(snap({ status, zon_w: 5, huis_w: 5 }), T0, false, T0);
      expect(v).toMatchObject({ live: false, reason: status, zon: null, huis: null });
    }
  });

  it("laat het cijfer van een sensor zonder verse waarde weg en zegt waarom", () => {
    const s = snap({ status: "onvolledig", injectie_w: null, huis_w: null });
    s.readings.injectie_vermogen = reading("oud", 2140);
    const v = viewOf(s, T0, false, T0);
    expect(v).toMatchObject({ live: true, zon: 3200, injectie: null, huis: null });
    expect(v.problems.map((p) => [p.role, p.reading.state])).toEqual([["injectie_vermogen", "oud"]]);
    expect(balance(v)).toBeNull();
  });

  it("verdeelt de twee balken over hetzelfde totaal", () => {
    const b = balance(viewOf(snap(), T0, false, T0));
    expect(b?.from).toEqual({ zon: 1, afname: 0 });
    expect(b?.to.huis).toBeCloseTo(1060 / 3200);
    expect(b?.to.injectie).toBeCloseTo(2140 / 3200);
    expect(balance(viewOf(snap({ zon_w: 0, afname_w: 0, injectie_w: 0, huis_w: 0 }), T0, false, T0))).toBeNull();
  });

  it("schrijft vermogen in W of kW", () => {
    expect(watt(0)).toBe("0 W");
    expect(watt(449.6)).toBe("450 W");
    expect(watt(2140)).toBe("2,14 kW");
    expect(watt(12_340)).toBe("12,3 kW");
  });

  it("zet passende sensoren bovenaan, met hun waarde en eenheid", () => {
    const all = [
      sensor("sensor.boiler_power", "vermogen", 0, "W"),
      sensor("sensor.inverter_input_power", "vermogen", 3200, "W", "Huawei omvormer"),
      sensor("sensor.p1_energy_import", "energie", 12345.678, "kWh"),
      sensor("sensor.dead", "vermogen", null, "W", "Kapot"),
    ];
    expect(candidates("zon_vermogen", "vermogen", all).map((s) => s.entity_id)).toEqual(["sensor.inverter_input_power", "sensor.boiler_power", "sensor.dead"]);
    expect(candidates("afname_teller", "energie", all).map((s) => s.entity_id)).toEqual(["sensor.p1_energy_import"]);
    const counters = [
      sensor("sensor.p1_energy_consumption_tarif_2", "energie", 2, "kWh", "P1 afname nacht"),
      sensor("sensor.p1_energy_production_tarif_1", "energie", 3, "kWh", "P1 injectie dag"),
      sensor("sensor.p1_energy_production_tarif_2", "energie", 4, "kWh", "P1 injectie nacht"),
      sensor("sensor.p1_energy_consumption_tarif_1", "energie", 1, "kWh", "P1 afname dag"),
    ];
    const first = (role: string) => candidates(role, "energie", counters)[0].name;
    expect([first("afname_teller"), first("afname_teller_nacht"), first("injectie_teller"), first("injectie_teller_nacht")]).toEqual(["P1 afname dag", "P1 afname nacht", "P1 injectie dag", "P1 injectie nacht"]);
    expect(sensorLabel(all[1])).toBe("Huawei omvormer (3.200 W)");
    expect(sensorLabel(all[2])).toBe("sensor.p1_energy_import (12.345,678 kWh)");
    expect(sensorLabel(all[3])).toBe("Kapot (unavailable)");
  });
});
