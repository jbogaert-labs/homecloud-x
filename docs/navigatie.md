# Navigation (plugin `navigatie`)

An own GPS in the platform, phase 1 of 3 (Jonas, 8/12/2026). Code: `api/app/navigatie/`,
`api/app/routers/navigatie.py`, `web/src/navigatie/`, route server `infra/valhalla/`. Tests:
`api/tests/test_navigatie.py`, `web/src/navigatie/navigatie.test.ts`.

## Rules

- **Plugin**, off by default: Admin → Plugins → Navigation. Off = no routes, no menu item, no
  JavaScript. On = only the API; there is no background task.
- **Offline first**: the map (tiles, fonts, icons) is on the platform. The browser only talks to
  the platform, never to Protomaps, Valhalla, Nominatim or a traffic source.
- **Online only for**: traffic info (every 2 minutes, only when someone requests the map or a
  route), searching addresses (Nominatim, max. 1 per second, 24 h cache) and installing a region.
  Searching nearby sends a box of ±1° around your location, rounded to 0.1° (not your exact
  location).
- **Your location in the browser**: "My location" and driving ask the browser for the location.
  For that the header `Permissions-Policy` has `geolocation=(self)` as long as the plugin is on
  (only the own pages; `app/main.py`, `_permissions_policy`). Off: `geolocation=()` as always. The
  separate web image (`web/nginx.conf`) follows the default (plugin off), there the location stays
  closed.
- **No secrets outside**: `GET /gezondheid` (without login) only says whether it works, no error
  texts; error messages of traffic sources go to `/verkeer` and `/route` without query string or
  `key=`/`token=` (ready for TomTom or HERE keys).
- **Performance**: MapLibre is one own chunk (± 308 kB gzip, limit `mapLib` in
  `web/scripts/budget.mjs`), only on `/navigatie`. The page itself is ± 3 kB. Looking up a tile =
  the root directory and at most one leaf directory from memory, one `pread`.

## Regions (installable packages)

`api/app/navigatie/regios.py`: Belgium, the Netherlands, Luxembourg, Benelux, France, Germany and
World. Per region one or more rectangles (map) and one or more OSM extracts from Geofabrik (route
data). Extending = one line more.

- **Map**: with HTTP range requests the platform reads the directories of the daily world map of
  Protomaps (`https://build.protomaps.com/YYYYMMDD.pmtiles`, ± 120 GB, zoom 0-15) and fetches only
  the tiles of the region. Own implementation of PMTiles v3 (`pmtiles.py`), no Go tool. Result:
  `<storage>/kaart/<region>.pmtiles`. World = download the whole file.
- **Size beforehand**: the table shows an estimate; "Compute size" reads the directories and gives
  the exact size. If it does not fit in the free space, the installation does not start.
- **Storage folder**: option "Storage folder for maps" (empty = `<data folder>/navigatie`). This
  way a large region can go on another disk than the NAS.
- **Route data**: the route server (`infra/valhalla`) asks for the list of OSM extracts at
  `GET /api/v1/navigatie/routedata` (without login) and rebuilds when it changes.
- Parts of a continent (all of Europe) come later: the cutting keeps all entries in memory; that
  is fine up to a large country (Germany, France), not for Europe.

## Traffic

`api/app/navigatie/verkeer.py`: an adapter layer (`Bron` with `meldingen()`), now one source:
`vvc` = Flemish Traffic Centre, `https://www.verkeerscentrum.be/uitwisseling/datex2v3full` (DATEX
II v3, refreshed every minute). The parser only looks at local names, so v2 works too. Accidents,
jams, roadworks, closures, obstacles, events; with the delay when the source gives it. Along a
route: incidents within 120 m, in order. Closed roads go as `exclude_locations` to Valhalla (car
only, can be turned off). Later: NDW (the Netherlands) and a TomTom/HERE key for worldwide (key
round), each a new class.

## API

See the docstring of `api/app/routers/navigatie.py`.

## Phase 2: offline in the Android app (0.6.0)

- Button *Navigation* at the top right in Media (and the shortcut `navigatie`). The map is
  MapLibre Native (`org.maplibre.gl:android-sdk` 12.3, Maven Central) in `apps/android/.../nav/`.
- **Maps** (screen *Maps*): fetch the regions from `GET /info` (`bytes`, `installed_at` =
  version, `bbox`) to the device. A WorkManager task with a notification first fetches the style
  (`GET /stijl/{light|dark}.json`), icons and fonts (`offline` in `/info`: stacks x ranges), then
  `GET /regios/{id}/bestand` with Range: continues after an interruption, starts over when the
  platform has a newer version meanwhile. By default only over Wi-Fi. *Update* appears when
  `installed_at` on the platform differs.
  - Continuing only on the same map (0.7.1): the task asks `/info` again first, sends `If-Range`
    with the ETag, and the file states its version in `X-Kaart-Versie`.
  - Space: first check whether the map fits with a 100 MB margin (otherwise a message on the map
    right away). A failed download says why (space, no longer on the platform, plugin off, log in
    again) and cleans up its half file; *Stop* and half downloads without a task are cleaned up
    too.
- **Offline**: the style becomes `pmtiles://file://<map>` + `file://` for fonts and icons
  (`NavLogic.offlineStyle`). The app picks the smallest map on the device that contains your
  location; without map the platform's tiles (`NavLogic.onlineStyle`, with the token via
  MapLibre's OkHttp). Outside all your maps also the platform's; only without network the largest
  map on the device.
- **Backup**: destinations, the last route and the maps do not go into the Google backup
  (privacy, and the 25 MB limit).
- **Navigating**: search and routes go via the platform (`/zoek`, `/route`); the last route is
  kept, so you keep driving without network (deviating then does not recompute). Your location
  with the LocationManager (no Google services), steps spoken (nl-BE), while navigating a
  foreground service (type location) with the next step in the notification (on the lock screen
  only "Navigation running"). Without location permission navigating does not start (first the
  question). Arrived: after 20 seconds navigating stops by itself.
- **Style**: the same layers as the web app. `web/scripts/navigatie-stijl.mjs` writes them to
  `api/app/navigatie/stijl/`; after an update of `@protomaps/basemaps`: `npm run navigatie:stijl`
  (otherwise a test fails).
- Not offline: search and a new route (Valhalla on the device is too heavy for now).

## Phase 3: in the car (0.7.0)

- **Android Auto** (`apps/android/.../auto/`): a navigation app via the Car App Library
  (`androidx.car.app:app` 1.4, category NAVIGATION). It draws the same `NavMap` on the car's
  screen (a virtual display with a Presentation on Android Auto's Surface) and follows the same
  `NavEngine` as the phone. A route you start on the phone is thus also in the car, and the other
  way round.
  - Screens: the map with the next step (arrow from `Turn`, Valhalla's maneuver type) and the
    arrival time; *Where to?* with recent destinations and *Search* (keyboard or the car's voice);
    a route preview with alternative and *Start*.
  - Template rules: at most one button with text in the action strip (with a route: *Start* +
    search as icon), minCarApiLevel 2 (buttons on the map, swipe and pinch).
  - "Navigate to ..." from the Google Assistant or another app comes in as `geo:` and opens the
    route preview.
  - Music stays the existing media app in Android Auto (MusicService).
  - **Sideloading**: Android Auto only shows apps from outside the Play Store after tapping
    *Settings → Android Auto → Version* ten times (developer), then in the three-dot menu
    *Developer settings → Unknown sources*. A debug APK accepts any host (also the Desktop Head
    Unit); a release APK only Google's hosts.
- **Media auto** (`launcher/AutoHome.kt`): an own home screen for a tablet or an Android screen
  in the car. It has a clock, the next step when you navigate, and large tiles for Navigation,
  Music, Conversations, Assistant, Live TV and Media, plus *All apps*. With the switch at the
  bottom it becomes the default home screen (an activity alias with HOME, off by default). The
  tile *Assistant* opens the web app with the panel open right away (`/?assistent=1`) via the same
  token bridge as Conversations.
- Not built: an own car operating system; Android Auto does not allow an own launcher, so "media
  auto" is the launcher on the screen itself, and Android Auto gets the navigation app.

## ClusterForge

- **Platform**: no new container, no migration. Folder `<DATA>/navigatie` (owner 10001,
  `platform-bijwerken.sh` prepares it). Storage: Belgium ± 1 GB, Benelux ± 2.5 GB, world ± 125 GB.
- **Route server**: stack `infra/valhalla` (see the README there): port 8002 in the LAN, RAM and
  disk per region in the README's table.
- **Firewall** (outgoing 443): see `infra/valhalla/README.md`.
