// Telefoon koppelen (plugin telefoon): de API (app/routers/telefoon.py).
import { api } from "../api";

export const API = "/api/v1/telefoon";

export interface PhoneMedia {
  app: string;
  title: string;
  artist: string;
  playing: boolean;
}

export interface Phone {
  id: string;
  name: string;
  model: string;
  os: string;
  app_version: string;
  /** false: ontkoppeld op de telefoon */
  enabled: boolean;
  created_at: string;
  last_seen_at: string | null;
  battery: number | null;
  charging: boolean | null;
  network: string;
  /** De telefoon stuurt zijn meldingen (de app heeft toegang) */
  notifications: boolean;
  /** Nu verbonden: opdrachten komen meteen aan */
  online: boolean;
  note_count: number;
  media: PhoneMedia | null;
}

export type PlayerStatus = "idle" | "playing" | "paused";

/** Een speler voor de afstandsbediening: een tabblad van de web-app (of een app). */
export interface Player {
  id: string;
  name: string;
  kind: "browser" | "app" | "tv";
  page: string;
  status: PlayerStatus;
  title: string;
  subtitle: string;
  position: number | null;
  duration: number | null;
  volume: number | null;
  can: string[];
  /** Seconden sinds de speler zich meldde */
  age: number;
}

export type PlayerIn = Omit<Player, "id" | "age">;

export interface Overview {
  devices: Phone[];
  players: Player[];
  /** De map voor bestanden van en naar de telefoon */
  folder: string;
}

/** Een melding op de telefoon. */
export interface PhoneNote {
  key: string;
  app: string;
  app_name: string;
  title: string;
  text: string;
  /** ms sinds 1970 (de tijd op de telefoon) */
  at: number;
  can_reply: boolean;
  can_dismiss: boolean;
  actions: string[];
}

export type CommandIn =
  | { kind: "ring"; text?: string }
  | { kind: "stop" }
  | { kind: "media"; action: "play_pause" | "play" | "pause" | "next" | "previous" | "stop" }
  | { kind: "volume"; action: "up" | "down" | "mute" }
  | { kind: "clipboard"; text: string }
  | { kind: "url"; text: string }
  | { kind: "dismiss"; key: string }
  | { kind: "reply"; key: string; text: string }
  | { kind: "action"; key: string; index: number }
  | { kind: "sync" };

export type ControlAction =
  | "play"
  | "pause"
  | "toggle"
  | "next"
  | "previous"
  | "stop"
  | "seek"
  | "seekby"
  | "volume"
  | "open";

export interface PlayItem {
  kind: "album" | "video";
  id: string;
  title?: string;
}

export interface ControlIn {
  action: ControlAction;
  value?: number;
  item?: PlayItem;
}

export function getOverview(): Promise<Overview> {
  return api.request("GET", `${API}/overview`);
}

export function getNotes(deviceId: string): Promise<PhoneNote[]> {
  return api.request("GET", `${API}/devices/${encodeURIComponent(deviceId)}/notifications`);
}

export function sendCommand(deviceId: string, body: CommandIn): Promise<void> {
  return api.request("POST", `${API}/devices/${encodeURIComponent(deviceId)}/commands`, body);
}

export function sendFile(deviceId: string, nodeId: string): Promise<void> {
  return api.request("POST", `${API}/devices/${encodeURIComponent(deviceId)}/file`, { node_id: nodeId });
}

export function renamePhone(deviceId: string, name: string): Promise<Phone> {
  return api.request("PATCH", `${API}/devices/${encodeURIComponent(deviceId)}`, { name });
}

export function removePhone(deviceId: string): Promise<void> {
  return api.request("DELETE", `${API}/devices/${encodeURIComponent(deviceId)}`);
}

export function getFolder(): Promise<{ id: string; name: string }> {
  return api.request("GET", `${API}/folder`);
}

export function getPlayers(): Promise<Player[]> {
  return api.request("GET", `${API}/players`);
}

export function putPlayer(sid: string, body: PlayerIn): Promise<void> {
  return api.request("PUT", `${API}/players/${encodeURIComponent(sid)}`, body);
}

export function deletePlayer(sid: string, keepalive = false): Promise<void> {
  return api.request("DELETE", `${API}/players/${encodeURIComponent(sid)}`, undefined, keepalive ? { keepalive: true } : {});
}

export function control(sid: string, body: ControlIn): Promise<void> {
  return api.request("POST", `${API}/players/${encodeURIComponent(sid)}/control`, body);
}
