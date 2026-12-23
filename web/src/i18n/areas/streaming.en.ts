// Streaming (plugin streaming): well-known streaming services from Media
import type { Translation } from "../types";
import type nl from "./streaming.nl";

const en: Translation<typeof nl> = {
  title: "Streaming",
  intro: "Your streaming services in one place. What can be embedded plays right here in the page; the rest opens in its own window (or in the service's app on your phone or TV).",
  tv: "Separate windows do not work on the TV: open Netflix, Prime Video and the other services with their own TV app. Your players below do work.",
  video: "Movies and series",
  music: "Music",
  open: "Open here",
  window: "In its own window",
  back: "Back",
  reload: "Reload",
  atService: "Open on {name}",
  frame: "{name} (embedded)",
  blocked: "The browser does not allow this address here yet. Reload the page, or open it in its own window.",
  siteHint: "Stays empty, or asks you to sign in and that fails? Open the service in its own window instead.",
  mode: {
    frame: "Plays right here in the page",
    wait: "Checking whether it works here…",
    window: "Opens in its own window",
  },
  kinds: {
    track: "track",
    album: "album",
    playlist: "playlist",
    artist: "artist",
    episode: "episode",
    show: "podcast",
    station: "radio station",
    video: "video",
    profile: "profile",
  },
  pins: {
    title: "My players",
    intro: "Paste a link to a track, album, playlist, artist or podcast from Spotify, Apple Music, Deezer, SoundCloud, Tidal or YouTube: it becomes that service's player, right here in the page. Full tracks when you are signed in to that service in this browser, otherwise previews.",
    link: "Link",
    name: "Name (optional)",
    add: "Add player",
    empty: "No players yet. Copy the link at the service (Share → Copy link) and paste it above.",
    remove: "Remove {title}",
  },
  why: {
    title: "What works and what does not?",
    drm: "Netflix, Prime Video, Apple TV, Disney+, YouTube and YouTube Music cannot be put inside another site: they forbid it with X-Frame-Options or frame-ancestors, and their video is DRM-protected (Widevine, PlayReady, FairPlay) and only plays in their own site or app. That is why media opens them in their own window, and the Android app (Android TV too) starts their own app. Signing in and playback happen there, as always.",
    music: "Spotify, Apple Music, Deezer, SoundCloud, Tidal and YouTube make their own players for embedding: a link becomes such a player here. Stremio Web is embedded here when the site allows it; to watch, Stremio needs a streaming server (the Stremio app on your computer or your own container).",
    apps: "In the Android app, Streaming is on the Media tab: a tap starts the service's app when it is installed, otherwise the site. Your players open there in the service's app. The desktop app opens separate windows in your normal browser, where DRM does work.",
    admin: "Choose services, set up Stremio Web or add your own services: Admin → Plugins → Streaming",
  },
};

export default en;
