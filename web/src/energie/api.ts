// Plugin energie (docs/energie.md): the API of /api/v1/energie and what the page makes of it. The
// browser never talks to Home Assistant; the server reads it (read-only).
import { api } from "../api";
import { fmt } from "../i18n";

export const API = "/api/v1/energie";

/** Why the value of a reading does or does not count now (api/app/energie/nu.py, judge). */
export type ReadingState = "ok" | "oud" | "geen_waarde" | "eenheid" | "ontbreekt";

export interface Reading {
  entity_id: string;
  state: ReadingState;
  /** In W or kWh; for "oud" the last value, which is not the current one. */
  value: number | null;
  name?: string;
  unit?: string;
  raw?: string;
  at?: string | null;
  age_s?: number | null;
  /** "meter": the value itself stayed the same, another sensor of the same meter is alive. */
  via?: string;
}

export type Status = "ok" | "onvolledig" | "onbereikbaar" | "geen_sensoren" | "niet_ingesteld";

export interface Snapshot {
  status: Status;
  at: string;
  max_leeftijd_s: number;
  zon_w: number | null;
  afname_w: number | null;
  injectie_w: number | null;
  huis_w: number | null;
  /** The inverter reports nothing new and the admin lets that count as 0 W. */
  zon_aangenomen?: boolean;
  readings: Record<string, Reading>;
  code?: string;
  message?: string;
}

export type RoleKind = "vermogen" | "energie";

export interface Config {
  sensoren: Record<string, string>;
  max_leeftijd_s: number;
  zelfde_meter: boolean;
  zon_stil_is_nul: boolean;
}

export interface Settings {
  config: Config;
  ha: { configured: boolean };
  roles: { id: string; kind: RoleKind }[];
}

export interface Sensor {
  entity_id: string;
  name: string;
  kind: RoleKind;
  state: string;
  value: number | null;
  unit: string;
  device_class: string;
  state_class: string;
  at: string | null;
  age_s: number | null;
}

export const getNow = (signal?: AbortSignal) => api.request<Snapshot>("GET", `${API}/nu`, undefined, { signal });
export const getSettings = () => api.request<Settings>("GET", `${API}/instellingen`);
export const saveSettings = (c: Config) => api.request<Settings>("PUT", `${API}/instellingen`, c);
export const getSensors = () => api.request<{ at: string; items: Sensor[] }>("GET", `${API}/sensoren`);

/** The page asks again this often; an answer older than STALE_MS is no longer "now". */
export const POLL_MS = 10_000;
export const STALE_MS = 35_000;

/** 450 → "450 W", 2140 → "2,1 kW" (nl). */
export function watt(w: number): string {
  const abs = Math.abs(w);
  if (abs < 1000) return `${fmt.number(Math.round(w))} W`;
  return `${fmt.number(w / 1000, { minimumFractionDigits: abs < 10_000 ? 2 : 1, maximumFractionDigits: abs < 10_000 ? 2 : 1 })} kW`;
}

/** What the picture of now may show. `live` is false when nothing may pass for current: the
 * server did not answer (in time), or Home Assistant did not. Then there are no numbers at all. */
export interface View {
  live: boolean;
  reason: "ok" | "laden" | "server" | "verlopen" | Exclude<Status, "ok" | "onvolledig">;
  zon: number | null;
  huis: number | null;
  afname: number | null;
  injectie: number | null;
  /** The parts whose sensor has no current value, with why. */
  problems: { role: string; reading: Reading }[];
}

const NOTHING = { zon: null, huis: null, afname: null, injectie: null, problems: [] };
const NOW_ROLES = ["zon_vermogen", "afname_vermogen", "injectie_vermogen"];

/**
 * From the last answer of the server to what is on the screen. `receivedAt` is when that answer
 * arrived (ms), `failed` whether the latest request failed: an earlier answer is then no longer
 * shown, however recent.
 */
export function viewOf(snap: Snapshot | null, receivedAt: number, failed: boolean, now: number = Date.now()): View {
  if (failed) return { live: false, reason: "server", ...NOTHING };
  if (!snap) return { live: false, reason: "laden", ...NOTHING };
  if (now - receivedAt > STALE_MS) return { live: false, reason: "verlopen", ...NOTHING };
  if (snap.status !== "ok" && snap.status !== "onvolledig") return { live: false, reason: snap.status, ...NOTHING };
  const problems = NOW_ROLES.filter((role) => snap.readings[role] && snap.readings[role].state !== "ok").map((role) => ({ role, reading: snap.readings[role] }));
  return { live: true, reason: "ok", zon: snap.zon_w, huis: snap.huis_w, afname: snap.afname_w, injectie: snap.injectie_w, problems };
}

/** The two bars of the picture: where the power comes from and where it goes, as shares of the
 * same total. Null while a part is unknown: half a balance would mislead. */
export function balance(v: View): { from: { zon: number; afname: number }; to: { huis: number; injectie: number } } | null {
  if (!v.live || v.huis === null || v.afname === null || v.injectie === null) return null;
  const zon = v.zon ?? 0;
  const total = Math.max(zon + v.afname, v.huis + v.injectie);
  if (total <= 0) return null;
  return { from: { zon: zon / total, afname: v.afname / total }, to: { huis: v.huis / total, injectie: v.injectie / total } };
}

/** Sensors that fit a part, the likely ones first: by what their id and name say. The first
 * pattern is what the part measures, the second tells a day counter from a night counter. */
const GRID_IN = /consum|afname|import|deliver|verbruik/i;
const GRID_OUT = /inject|export|return|produc|teruglever/i;
const SOLAR = /solar|inverter|omvormer|pv|zon|huawei|yield|opbrengst/i;
const DAY = /dag|day|tarif+_?1|high|hoog/i;
const NIGHT = /nacht|night|tarif+_?2|low|laag/i;
const HINTS: Record<string, [RegExp, RegExp?]> = {
  afname_vermogen: [GRID_IN],
  injectie_vermogen: [GRID_OUT],
  zon_vermogen: [SOLAR],
  kwartier: [/average_demand|kwartier|quarter/i],
  maandpiek: [/maximum_demand|maandpiek|peak|piek/i],
  afname_teller: [GRID_IN, DAY],
  afname_teller_nacht: [GRID_IN, NIGHT],
  injectie_teller: [GRID_OUT, DAY],
  injectie_teller_nacht: [GRID_OUT, NIGHT],
  zon_teller: [SOLAR, /total|totaal|totale/i],
};

export function candidates(role: string, kind: RoleKind, sensors: Sensor[]): Sensor[] {
  const [first, second] = HINTS[role] ?? [];
  const has = (re: RegExp | undefined, s: Sensor) => (re && (re.test(s.entity_id) || re.test(s.name)) ? 0 : 1);
  const score = (s: Sensor) => has(first, s) * 2 + (has(first, s) === 0 ? has(second, s) : 0);
  return sensors
    .filter((s) => s.kind === kind)
    .map((s, i) => ({ s, i }))
    .sort((a, b) => score(a.s) - score(b.s) || a.i - b.i)
    .map((x) => x.s);
}

/** "P1 afname (412 W)": the name with the value and unit now, as the picker shows it. */
export function sensorLabel(s: Sensor): string {
  const value = s.value === null ? s.state || "?" : `${fmt.number(s.value, { maximumFractionDigits: 3 })} ${s.unit}`;
  return `${s.name} (${value})`;
}
