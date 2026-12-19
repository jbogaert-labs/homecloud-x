import type { Translation } from "../types";
import type nl from "./luisteren.nl";

const en: Translation<typeof nl> = {
  title: "Listening",
  period: "Period",
  periods: { "7": "Last 7 days", "30": "Last 30 days", "365": "Last year", "0": "All time" },
  plays: { one: "{n} listen", other: "{n} listens" },
  time: "Listening time",
  tracks: { one: "{n} different track", other: "{n} different tracks" },
  artists: { one: "{n} artist", other: "{n} artists" },
  topTracks: "Most played tracks",
  topArtists: "Most played artists",
  topAlbums: "Most played albums",
  timesPlayed: { one: "{n}×", other: "{n}×" },
  empty: "Nothing listened to yet",
  emptyText: "A track counts once you heard half of it, or 4 minutes. Play something and come back.",
  smart: "Smart playlists",
  showAll: "Show all",
  save: "Save as playlist",
  saved: "Playlist {name} created with {n} tracks",
  forget: "Clear listening history",
  forgetConfirm: "Clear the whole listening history of this profile? This cannot be undone.",
  forgotten: "Listening history cleared",
  kinds: {
    most_played: "Most played",
    forgotten: "Not heard in a while",
    recent: "Recently added",
  },
  kindText: {
    most_played: "What you listened to most.",
    forgotten: "Tracks you used to play, but not in the last 60 days.",
    recent: "What was added to your music libraries in the last 30 days.",
  },
  kindEmpty: {
    most_played: "Nothing listened to yet.",
    forgotten: "Nothing forgotten: you heard everything you play often in the last 60 days.",
    recent: "No music was added in the last 30 days.",
  },
  lb: {
    title: "ListenBrainz",
    text: "Also send what you listen to to your ListenBrainz account (scrobbling). Only your own profile, and only what you hear after linking.",
    token: "User token",
    tokenHelp: "Find it on listenbrainz.org under Settings → User token.",
    connect: "Link",
    connected: "Linked as {name}",
    disconnect: "Unlink",
    disconnected: "ListenBrainz unlinked",
    sent: { one: "{n} listen sent", other: "{n} listens sent" },
    waiting: { one: "{n} waiting", other: "{n} waiting" },
    lastSent: "last {when}",
    badToken: "ListenBrainz refuses the token. Link again with a new token.",
    rejected: "ListenBrainz refused a few listens.",
    mainOnly: "Only the account itself can link ListenBrainz, not from another profile.",
  },
};

export default en;
