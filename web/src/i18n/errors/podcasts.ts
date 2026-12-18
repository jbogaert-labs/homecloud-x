// Foutcodes van Podcasts (plugin podcasts; app/routers/podcasts.py). De Nederlandse tekst komt
// van de server, dit is de Engelse.
export default {
  podcast_not_found: { en: "Not found" },
  podcast_feed: { en: "This feed cannot be used" },
  podcast_guest: { en: "Not for guests" },
} satisfies Record<string, { en: string }>;
