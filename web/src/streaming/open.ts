// Pure hulpjes van de pagina Streaming (plugin streaming, StreamingPage.tsx; docs/streaming.md)
import type { Locale } from "../i18n";
import type { Pin, Service } from "./api";

/** Wat een ingebedde muziekspeler mag: zoals de insluitcode van Spotify, Apple Music en Deezer
 * (encrypted-media: volledige nummers als je bij de dienst bent ingelogd). */
export const PLAYER_ALLOW = "autoplay; clipboard-write; encrypted-media; fullscreen; picture-in-picture";

/** Stremio Web of een eigen dienst over de hele pagina: zoals de ingebedde pagina's
 * (inbedden/EmbedPage.tsx), plus volledig scherm en DRM voor wat de site zelf afspeelt. */
export const SITE_ALLOW = "fullscreen; autoplay; encrypted-media; picture-in-picture";
export const SITE_SANDBOX =
  "allow-scripts allow-same-origin allow-forms allow-popups allow-popups-to-escape-sandbox allow-downloads allow-modals allow-top-navigation-by-user-activation";

/** Hoe de knop Openen werkt: in de pagina (frame), nog nakijken (wait) of in een eigen venster. */
export type OpenMode = "frame" | "wait" | "window";

export function openMode(s: Service, probed: Record<string, boolean | undefined>): OpenMode {
  if (s.mode === "frame") return "frame";
  if (s.mode === "window") return "window";
  const ok = probed[s.id];
  if (ok === undefined) return "wait";
  return ok ? "frame" : "window";
}

/** De uitleg in de taal van de gebruiker (een eigen dienst heeft er geen). */
export function noteOf(s: Service, l: Locale): string {
  return l === "en" ? s.note_en || s.note : s.note;
}

/** De diensten per soort, in de volgorde van de server. */
export function groups(services: readonly Service[]): { video: Service[]; music: Service[] } {
  return {
    video: services.filter((s) => s.kind === "video"),
    music: services.filter((s) => s.kind === "music"),
  };
}

/** De hoogte van een speler: vast, of 16:9 bij video (hooguit 720 px). */
export function playerHeight(pin: Pick<Pin, "height" | "video">, width: number): number {
  if (!pin.video || width <= 0) return pin.height;
  return Math.min(720, Math.max(180, Math.round((width * 9) / 16)));
}

/** De naam van een dienst voor een speler ("spotify" → "Spotify"), ook als hij niet getoond wordt. */
const NAMES: Record<string, string> = {
  spotify: "Spotify",
  applemusic: "Apple Music",
  deezer: "Deezer",
  soundcloud: "SoundCloud",
  tidal: "Tidal",
  youtube: "YouTube",
};

export function serviceName(id: string): string {
  return NAMES[id] ?? id;
}

/** De twee letters op de tegel van een dienst (geen logo's van derden in het platform). */
export function initials(name: string): string {
  const words = name
    .replace(/[^\p{L}\p{N} ]/gu, " ")
    .split(/\s+/)
    .filter(Boolean);
  if (words.length === 0) return "?";
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
  return (words[0][0] + words[1][0]).toUpperCase();
}

/** Een vaste kleur per dienst (uit de naam), zodat de tegels uit elkaar te houden zijn. */
export function hue(name: string): number {
  let h = 0;
  for (const ch of name) h = (h * 31 + ch.codePointAt(0)!) % 360;
  return h;
}
