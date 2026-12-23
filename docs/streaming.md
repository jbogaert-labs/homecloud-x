# Streaming

The **Streaming** plugin (off by default) adds a *Streaming* page to *Media* with Stremio,
Netflix, Prime Video, Apple TV, Disney+, YouTube, Spotify, Apple Music, Deezer, SoundCloud, Tidal
and YouTube Music. Turn it on in *Admin → Plugins → Streaming*.

## What can and cannot be embedded

| Service | In the web app | Android app (phone and Android TV) |
|---|---|---|
| Netflix, Prime Video, Apple TV, Disney+, YouTube Music | Opens in its own window | Starts the service's app |
| YouTube | Site in its own window; a video or playlist link becomes a player | Starts the app |
| Spotify, Apple Music, Deezer, SoundCloud, Tidal | Web player in its own window; a link becomes the service's own player in the page | Starts the app; saved links open in it |
| Stremio | Embedded when the site allows it, otherwise its own window | Starts the Stremio app |

Netflix and the other paid video services forbid being shown inside another site
(`X-Frame-Options` / `frame-ancestors`), and their video is DRM-protected (Widevine, PlayReady,
FairPlay): it only plays on their own site or in their own app. The platform does not work
around that. You log in and play there, as always.

Music services make their own players for embedding. Under **My players** you paste a link to a
track, album, playlist, artist or podcast; it becomes that player. You hear full tracks when you
are logged in to that service in the same browser, otherwise previews.

For Stremio and your own services, the server checks the site's headers when you open the page
and embeds it only when the site allows it. To watch in Stremio you need a streaming server: the
Stremio app on your computer or your own container, chosen in Stremio under *Settings →
Streaming server*.

## Settings

- **Services shown**: ids separated by commas, in page order (`stremio, netflix, prime, appletv,
  disney, youtube, spotify, applemusic, deezer, soundcloud, tidal, ytmusic`). Empty: all.
- **Stremio Web address**: empty means `https://web.stremio.com`. Use https on the same domain
  as media for your own Stremio Web.
- **Own services**: `Name|https://address|android.package`, separated by semicolons. The Android
  package is optional; with it the Android app starts that app.

## Client apps

- **Android** (0.11.0): a *Streaming* button on the Media tab. A tap starts the service's app
  (on Android TV its TV app first, e.g. `com.netflix.ninja`); if it is not installed, the site
  opens, and otherwise the Play Store.
- **Desktop** (0.7.0): windows the web app opens (such as Netflix) go to your normal browser,
  where DRM and your logins work.
- **TV apps (webOS, Tizen)**: the TV browser cannot start other TV apps; open Netflix and the
  others with their own TV app. Your music players do work on the page.
