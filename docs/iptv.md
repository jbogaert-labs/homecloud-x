# Live TV (IPTV)

Live TV from your own IPTV subscription, in the platform itself: a channel list (m3u), a guide
(XMLTV) and watching in the browser, on the TV (webOS app, via `/live`) and in the Android app.
Without an extra container or program: the app fetches the stream, the media worker (ffmpeg,
which is already there) converts it.

## Setup (admin)

**Admin → Media → Live TV**:

1. **Channel list (m3u):** the address of your m3u (with Xtream Codes something like
   `http://provider:8080/get.php?username=…&password=…&type=m3u_plus&output=ts`), or an m3u file.
   It contains your logins: the platform stores it encrypted (with the app secret) and shows it
   nowhere, not even on this page. Leaving it empty on save keeps the current list.
2. **Guide (XMLTV):** `https://epgiptv.example.com/guide.xml` (the stack `epg_iptv` on
   media-cluster). If that address does not work from the platform (no hairpin NAT to your own
   domain), use the LAN address: `http://192.168.1.145:3675/guide.xml`. The guide links to the
   channels via `tvg-id` in the m3u = `channel id` in the guide. Empty: the guide the m3u itself
   names (`url-tvg`), if there is one.
3. **Channels at once:** how many connections your provider allows (often 1 or 2). One channel is
   one connection, however many people watch it.
4. **Picture:** *Copy when possible* (default: H.264 passes unchanged, little CPU; other video
   such as MPEG-2 or HEVC is converted automatically) or *Always convert* (720p H.264, more CPU).
5. **Save and refresh.** The platform reads the m3u right away (if that fails, it stores
   nothing) and then fetches list and guide. That happens by itself every 6 hours; **Refresh now**
   does it right away.

Below: who is watching now (per channel: viewers, copied or converted), and **Show channels** to
hide channels (e.g. radio or duplicate channels). A hidden channel does not play and is not in
the list. **Clear live TV** removes list, guide, favourites and settings.

## Watching

- **Web:** Media → **Live TV** (`/live`). On the left the player with now and next, on the right
  the channels (search, group, favourites only, ★ for a favourite) or the **Guide** (6 hours,
  Earlier/Later/Now; clicking a programme gives the description and *Watch*).
- **TV (webOS app):** TV mode opens the web pages; Media → Live TV. Channel+ and Channel- on the
  remote switch channels, the arrows and OK do the rest.
- **Android app:** Media → **Live TV**; choosing a channel plays it.
- Guests (shared links) do not see live TV.

## How it works

- `api/app/iptv/`: `m3u.py` and `xmltv.py` read list and guide, `refresh.py` is the task
  `iptv.refresh` (queue media_net), `upstream.py` reads the provider's stream (MPEG-TS, or HLS
  with TS segments), `tuner.py` shares one stream per channel with all viewers, `fmp4.py` cuts the
  output into init and fragments, `logos.py` fetches the logos via a signed address.
- The media worker gets a new operation `live` (`media/worker/ops/live.py`): the app writes the
  provider's bytes into a pipe, the worker only gets the read side (no address, no logins, no
  network). Output: fMP4 with one fragment per keyframe; audio always AAC.
- The browser reads `GET /api/v1/iptv/channels/{id}/live` with fetch and feeds it to MediaSource
  (`web/src/live/engine.ts`); the codecs are in the header `X-Codecs`. Android plays the same
  stream with ExoPlayer.
- When all tuners are busy, first a channel nobody watches any more stops; otherwise the player
  says which channels are running (503 `iptv_busy`). Twenty seconds without viewer: the tuner
  stops.
- Tables (migration 0022): `iptv_channel` (the stream address encrypted), `iptv_programme`,
  `iptv_favorite`. The settings are in `setting` (`iptv_settings`).

## In the cluster

No new container and no new port: the ClusterForge template does not need to change. The tuners
live in the memory of the node with the VIP (that is where the traffic comes in). After a
takeover by another node the players reconnect. The platform must be able to reach the outside
(the provider and the guide).

## Limits (now)

- No recording, no rewatching or pausing beyond the browser's buffer.
- HLS with encrypted segments (`#EXT-X-KEY`) or fMP4 segments is not read; Xtream Codes gives
  plain TS and works.
- Subtitles (teletext, DVB) do not come along.
- iPhone: only in Safari from iOS 17.1 (ManagedMediaSource).

## As a plugin (6-12-2026)

Live TV is the built-in plugin `iptv` (`api/app/plugins/catalog.py`, docs/plugins.md): installed
and on by default, so nothing changes after the update. Turning it off in **Admin → Plugins**:

- no routes any more (`/api/v1/iptv/*`, `/api/v1/admin/iptv/*`): the web app, Android and webOS
  get 404; the modules are not imported (after a restart no longer in memory either);
- refreshing list and guide (`iptv.refresh`) is no longer queued;
- the web app shows no Live TV button in Media, no block in Admin → Media and `/live` says live
  TV is off.

The channels, the guide, the favourites and the settings (with the m3u) stay in the database
(migration 0022). Turning it on again brings everything back, without restart.
