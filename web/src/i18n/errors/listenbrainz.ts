// Error codes of the ListenBrainz link (app/media/listenbrainz.py). The Dutch text comes from the
// server; this is the English one.
export default {
  listenbrainz_token: { en: "ListenBrainz does not know this token" },
  listenbrainz_unreachable: { en: "ListenBrainz cannot be reached right now" },
} satisfies Record<string, { en: string }>;
