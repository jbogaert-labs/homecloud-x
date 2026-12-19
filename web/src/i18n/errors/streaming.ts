// Foutcodes van Streaming (api/app/routers/streaming.py)
export default {
  streaming_link: {
    en: "This link cannot become a player (Spotify, Apple Music, Deezer, SoundCloud, Tidal or YouTube: a track, album, playlist, artist or video)",
  },
  streaming_short_link: { en: "This is a short link: open it and copy the full link" },
  streaming_too_many: { en: "Too many players; remove one first" },
  streaming_pin_not_found: { en: "This player no longer exists" },
  streaming_service_not_found: { en: "This service is not turned on" },
} satisfies Record<string, { en: string }>;
