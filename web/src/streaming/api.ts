// De API van Streaming (plugin streaming, api/app/routers/streaming.py; docs/streaming.md)
import { api } from "../api";

const API = "/api/v1/streaming";

export interface Service {
  id: string;
  name: string;
  kind: "video" | "music";
  web: string;
  /** frame: altijd ingebed; probe: vraag de server (embed()); window: eigen venster */
  mode: "frame" | "probe" | "window";
  android: string;
  android_tv: string;
  embeds_links: boolean;
  note: string;
  note_en: string;
  custom: boolean;
}

export interface Pin {
  id: string;
  link: string;
  title: string;
  service: string;
  kind: string;
  url: string;
  height: number;
  video: boolean;
}

export interface Overview {
  services: Service[];
  pins: Pin[];
}

export function overview(): Promise<Overview> {
  return api.request<Overview>("GET", API);
}

/** Mag de dienst ingebed op deze pagina? (de server kijkt de headers van de site na) */
export function embed(id: string, page: string = window.location.origin): Promise<{ url: string; embed: boolean }> {
  return api.request("GET", `${API}/embed/${encodeURIComponent(id)}?page=${encodeURIComponent(page)}`);
}

export function addPin(link: string, title: string): Promise<Pin> {
  return api.request<Pin>("POST", `${API}/pins`, { link, title });
}

export function removePin(id: string): Promise<void> {
  return api.request<void>("DELETE", `${API}/pins/${encodeURIComponent(id)}`);
}
