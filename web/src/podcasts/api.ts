// De API van de plugin podcasts (api/app/routers/podcasts.py).
import { api } from "../api";

const API = "/api/v1/podcasts";
const enc = encodeURIComponent;

export interface Feed {
  id: string;
  url: string;
  title: string;
  author: string;
  description: string;
  image: string;
  cover: string;
  link: string;
  auto_download: boolean;
  keep: number;
  refreshed_at: string | null;
  refresh_error: string | null;
  episodes: number;
  unplayed: number;
  downloaded: number;
  latest_at: string | null;
}

export interface Episode {
  id: string;
  feed_id: string;
  feed_title?: string;
  cover?: string;
  title: string;
  description: string;
  published_at: string | null;
  duration_s: number | null;
  image: string;
  mime: string;
  size: number | null;
  downloaded: boolean;
  pinned: boolean;
  download_error: string | null;
  position_s: number;
  played: boolean;
  listened_at: string | null;
}

export interface EpisodePage {
  feed: Feed;
  items: Episode[];
  next: number | null;
}

export interface Playing extends Episode {
  url: string;
}

export interface OpmlResult {
  added: number;
  failed: { url: string; title: string; error: string }[];
}

export const feeds = () => api.request<Feed[]>("GET", `${API}/feeds`);
export const subscribe = (url: string, autoDownload: boolean) =>
  api.request<Feed>("POST", `${API}/feeds`, { url, auto_download: autoDownload });
export const patchFeed = (id: string, body: { auto_download?: boolean; keep?: number }) =>
  api.request<Feed>("PATCH", `${API}/feeds/${enc(id)}`, body);
export const unsubscribe = (id: string) => api.request<void>("DELETE", `${API}/feeds/${enc(id)}`);
export const refresh = (id: string) => api.request<Feed & { new: number }>("POST", `${API}/feeds/${enc(id)}/refresh`);
export const allPlayed = (id: string) => api.request<void>("POST", `${API}/feeds/${enc(id)}/played`);
export const episodes = (id: string, offset = 0) =>
  api.request<EpisodePage>("GET", `${API}/feeds/${enc(id)}/episodes?offset=${offset}&limit=50`);
export const listEpisodes = (view: "continue" | "new") =>
  api.request<Episode[]>("GET", `${API}/episodes?view=${view}`);
export const play = (id: string) => api.request<Playing>("POST", `${API}/episodes/${enc(id)}/play`);
export const saveProgress = (
  id: string,
  body: { position_s: number; duration_s?: number | null; played?: boolean },
  keepalive = false,
) => api.request<Episode>("PUT", `${API}/episodes/${enc(id)}/progress`, body, keepalive ? { keepalive: true } : {});
export const download = (id: string) => api.request<Episode>("POST", `${API}/episodes/${enc(id)}/download`);
export const removeDownload = (id: string) => api.request<Episode>("DELETE", `${API}/episodes/${enc(id)}/download`);

export async function importOpml(file: File): Promise<OpmlResult> {
  const form = new FormData();
  form.append("file", file);
  const res = await api.rawRequest(`${API}/opml`, { method: "POST", body: form });
  return (await res.json()) as OpmlResult;
}

export async function exportOpml(): Promise<void> {
  const res = await api.rawRequest(`${API}/opml`);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = "podcasts.opml";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
