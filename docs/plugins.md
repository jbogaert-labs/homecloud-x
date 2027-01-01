# Plugins

As of 1-12-2026. Goal: be able to install our own features and integrations as plugins, so the
system gets lighter; the editors (Video editing, Drawing, …) as plugins; later the existing
integrations too. Everything was in use at the time, so at the transition everything that existed was
installed and on by default.

**Speed is priority 1.** The guidelines (1-12) and where they are in this design:

| # | Guideline | How |
|---|---|---|
| 1 | Small core; off = zero cost | off = module not imported, no route, no task, no JS loaded (see "What off means") |
| 2 | Lazy loading | backend: import only when switched on (`runtime.py`); web: every plugin its own chunk behind `pluginOn()` |
| 3 | Fixed extension points | manifest: `routers`, `tasks`, `hooks` (fixed hook points, e.g. `torrent_search`); web: Tools registry, right-click actions, menu, admin blocks with a `plugin` field. No monkeypatching |
| 4 | Heavy things outside the base image | editors as a download into `data_dir/plugins/`; GPU work stays in the separate workers (upscaler, subtitler) |
| 5 | Not in the critical path | no plugin check when browsing/playing/searching; background work through the task queue with its limits (GPU window :20-:35) |
| 6 | Manifest, on/off without restart | `catalog.Plugin`: version, permissions, dependencies, migrations, routers, tasks |
| 7 | Perf budget in CI | fixed: `api/tests/test_plugins_kosten.py` (a plugin that is off is not imported) and `npm run budget` (no plugin code in the first load or Files); measured: `e2e/perf/plugins_budget.py` (startup time, memory, first page with `PLATFORM_PLUGINS_FORCE=uit` versus `=aan`) in the Performance job |
| 8 | A plugin error does not bring down the core | error when attaching or in a task: only that plugin, visible in /beheer; tasks restart after 60 s |
| 9 | Nextcloud only through an adapter | research in `docs/plugins-nextcloud.md`, never in the core |

## What a plugin is

A plugin is an **own** part of the platform that you install, switch on and off and remove in
**/beheer → Plugins**. No third-party code we do not know: the list of plugins is in the code
(`api/app/plugins/catalog.py`). That way everything stays reviewed, tested and in one image, and a
plugin can do nothing the rest of the platform may not.

There are two kinds:

| Kind | Where the code is | Install | Remove |
|---|---|---|---|
| **built-in** (e.g. Sport, Live TV, Torrents) | in the image | only marks it "installed" | switches it off and hides it; your data is kept |
| **with download** (e.g. the editors) | heavy files outside the image | the server fetches the files (fixed version, sha256 checked) into `data_dir/plugins/<id>/` | the files go; your own files in Files stay |

A plugin with download makes the **image** lighter: Drawing (±200 MB wasm) and Video editing (±70 MB)
are no longer in it. Whoever does not use them never downloads them.

## Manifest

Every plugin is one `catalog.Plugin` in `api/app/plugins/catalog.py`: `id`, `category` (editor,
integration, feature), `menu` (required: the main menu category, `start`, `bestanden`,
`communicatie`, `media`, `camera`, `thuis`, `studio`, `tools` or `browser`, or `systeem` without a
place of its own in the menu or in Beheer; 8-12: Workshop became Studio and Tools) with optionally
`subgroup` (a heading within that category, `catalog.SUBGROUPS`; without a heading a page is at the
top; Beheer → Plugins groups by it; a page of its own is one line in `web/src/nav/apps.ts` in the same
category and under the same heading, for the mega menu, the launcher and the favourites, and
`api/tests/test_plugins.py` checks that), name and description (nl and en), `version`, `asset`
(download: address, sha256, size), `requires` (other plugins), `routers` and `tasks` (as
`"module:name"`), `permissions` (for information in /beheer), `migrations`, `hooks`, `options` and
`off_by_default` (built in, but off by default: e.g. a plugin that opens a port).

- `hooks`: (point, `"module:name"`) for a fixed hook point in the core. The core asks
  `plugins.hooks(state, point)` and only gets the hooks of plugins that are on, imported only then; a
  hook that does not load or fails leaves the rest working. Points now: `torrent_search` (an extra
  search source in Media → Torrents, see `app/arr/torrents.py`, `Extra`) and `app_password_created`
  (after creating an app password, with the password itself; SMB keeps its NT hash, see
  `docs/nas-protocollen.md`), `own_host` (see below) and `smb_printer` (print shares in the own SMB
  server: the `printserver` plugin says which share is a printer and accepts the job, see
  `docs/printserver.md`).
- `own_host_option`: the name of the option with the plugin's **own address** (e.g.
  `https://browser.example.com`). If the plugin is on and that address is filled in, every request
  for that host name goes to the plugin's `own_host` hook (middleware `OwnHosts` in `app/main.py`;
  WebSockets through the tunnel, `app/office/tunnel.py`), and never to the platform's API or pages.
  The hook is an ASGI app with `upgrade`, `admit`, `still`, `forget_login`, `forget_user` and
  `idle_seconds` for the tunnel. Meant for content that must not live under the platform's origin;
  see `docs/browser.md`. The own address can never be the platform's address (Beheer → Plugins refuses
  that: `own_host_is_platform`).
- `frame_option`: the name of the option with an **address the web app embeds** (iframe; plugins
  `home-assistant` and `homepage`; `gaming`, `docs/gaming.md`). If the plugin is on and it is a valid
  http(s) address, only its origin is added to `frame-src` in the web app's CSP
  (`plugins.frame_sources`, `main.web_csp`; the HTML then gets another ETag). Without such a plugin
  the CSP is exactly that of `web/nginx.conf`. See `docs/inbedden.md`.
- `options`: settings (`catalog.Option`: text, url, number, on/off or secret) that Beheer → Plugins
  shows under **Settings**. They are in the plugin's state; a secret never goes back to the browser.
  In code: `plugins.options_of(state, id)`.

A plugin's migrations are in the normal Alembic chain (one head). Their tables stay when the plugin
is off or removed: that way data is never lost, and switching on needs no migration. An empty table
costs nothing.

**Stable or experimental** (14/12): `catalog.STABLE` is the list of stable plugins (in daily use and
rolled out for a while). Every other plugin, so also every new one, gets the label *Experimental* in
Beheer → Plugins (`experimental` in `GET /api/v1/admin/plugins`). A plugin only moves to `STABLE`
after it has run for a while without big changes.

## What "off" means

A plugin that is off (or not installed):

- **API**: its routers are not imported and not attached (`app/plugins/runtime.py`). A request falls
  through to the rest and gives 404. Switching on imports the module and puts the routes before the
  web app's catch-all, without restart; switching off removes them.
- **Background**: its `tasks` do not run. Switching on starts them, switching off cancels them. A
  task that fails only affects that plugin (visible in /beheer) and restarts after 60 s.
- **Cost to the core**: one primary-key lookup of setting "plugins" per 5 s per process (to follow
  other nodes), regardless of the number of requests. Nothing on the path of browsing, playing or
  searching.
- A route in a core router that belongs to a plugin (e.g. an action in files.py) gets
  `Depends(plugins.require("<id>"))`: off = `404 plugin_off`.
- **Web app**: the plugin's menu items, Tools cards, right-click actions and admin blocks are gone.
  Their code is in a chunk of its own that the browser then never loads (`usePlugins()` /
  `pluginOn("<id>")` in `web/src/plugins/`).
- **Static files** (editors): `/editors/<kind>/` gives 404 `editor_missing`.

Data is **never** erased when switching off or removing. Installing or switching on again brings
everything back as it was.

## Where the state is

In the `setting` table, key `plugins` (no migration needed):

```json
{"video-edit": {"installed": true, "enabled": true, "version": "0.21.0", "installed_at": "…"},
 "sport": {"installed": true, "enabled": false}}
```

A plugin without a row gets the catalogue default (`Plugin.default_on`): built-in plugins are
installed; the **stable** ones are on, except `off_by_default` and `OFF_ON_NEW_INSTALL` (the
download and IPTV plugins); **experimental** ones are off, except `EXPERIMENTAL_ON_NEW_INSTALL`
(About & updates). Plugins with a download are not installed by default.

Up to 0.10.1 every built-in plugin was on by default (`Plugin.old_default_on`). So that an update
never turns anything off, `plugins.keep_old_defaults` runs once per database before the plugins
start (marker: setting `plugins_defaults`): on an installation that has a user, it writes a row
with `enabled: true` for every plugin that was on by default then and is off by default now. A new
installation (no user yet) keeps the new defaults. `PLATFORM_PLUGIN_DEFAULTS=aan` uses the old
defaults everywhere (the API and e2e test suites set it).

Every process keeps the state in memory and rereads it every `CACHE_S` (5 s); whoever changes
something attaches right away in their own process. On another cluster node it takes at most 5 s. The
files of a plugin with download are in `data_dir`, so in the cluster on SeaweedFS, and are the same
on every node.

## Installing with download

`POST /api/v1/admin/plugins/{id}/install`:

1. The server fetches the zip file from the fixed address in the catalogue (GitHub release, fixed
   version), into a temporary file in `data_dir/plugins/.tmp/`.
2. Check of the sha256. If it does not match: stop, nothing installed, error in /beheer.
3. Extract (safely: no paths outside the folder), leave out what the catalogue says (`.htaccess`),
   also gzip the large files (as the Dockerfile used to), check that the expected files are there.
4. Only then put the folder in place (`data_dir/plugins/<id>/<version>/`) and write the state.

It runs in the background; /beheer shows the progress. No internet on the server? Then the
administrator can upload the same zip file themselves (`POST …/{id}/upload`): the same sha256 check.

A new version of an editor is a change in the catalogue (version + sha256). After updating, /beheer
shows "Update to x.y.z"; the old version keeps working until you update.

## API

| Route | Who | What |
|---|---|---|
| `GET /api/v1/plugins` | everyone logged in | `{"on": ["sport", …]}`: which plugins are on (the web app, `web/src/plugins/`) |
| `GET /api/v1/admin/plugins` | administrator | all plugins with state, version, size, progress |
| `POST /api/v1/admin/plugins/{id}/install` | administrator | install (with download: 202, in the background) |
| `POST /api/v1/admin/plugins/{id}/upload` | administrator | install from a zip file uploaded by hand |
| `POST /api/v1/admin/plugins/{id}/enable` / `disable` | administrator | switch on or off |
| `PUT /api/v1/admin/plugins/{id}/options` | administrator | `{"values": {…}}`: save settings (empty secret = old value) |
| `DELETE /api/v1/admin/plugins/{id}` | administrator | remove (see above: data stays) |

## Order of the work

Each piece was a PR of its own:

1. **Core**: manifest, state, attaching without restart, API, /beheer → Plugins, `pluginOn()` in the
   web app. (The first PR.)
2. **Editors**: Video editing (#201) and Drawing (#202) become plugins with download; the `editors`
   stage disappears from the Dockerfile.
3. **Photo editing** (PhotoCraft) as the third editor plugin. Upstream has no host bridge yet; see
   `docs/plugins-editors.md` once that PR exists.
4. **Existing features**, each its own PR, installed and on by default: Sport, Live TV (IPTV),
   YouTube, Torrents/Prowlarr, Film/series downloading (arr), Upscaling, Subtitles (Whisper), Agenda,
   Tools, Office. Per PR: `routers` and `tasks` in the manifest, menu and admin blocks through
   `pluginOn`, and a test that "off" really gives 404 and that the data stays.
5. **Perf budget in CI** (guideline 7): API startup time, time to the first page and the size of the
   first load, with all plugins off and all on; fail on a regression.
6. **The Pirate Bay** (`tpb`, built in, on): an extra search source for Torrents through the apibay
   JSON API (`app/arr/tpb.py`), with the address as a setting (a mirror if it is blocked). Works without
   Prowlarr too; only qBittorrent is needed to download.
7. **The platform as a NAS** (`docs/nas-protocollen.md`): `nas` (NAS access: permissions per user and
   protocol, built in and on) and per protocol a plugin that is **off** by default (`off_by_default`:
   it opens a port). First `nas-sftp`; then FTP, NFS and SMB.
8. **Insights** (`inzichten`, built in, on): dashboards and monitoring, see `docs/inzichten.md`. Own
   migration (0041), a meter task and its own charts.
9. **Existing features converted (6-12)**, each built in and on by default: `iptv` (Live TV),
   `sport`, `youtube`, `lidarr`, `whisper` (subtitles, like upscale), `upscale`, `mediabeheer`
   (downloading films and series: monitoring, requests, Torrents, torrent sites; `tpb` requires it),
   `nextcloud` (Nextcloud apps and WebDAV; app passwords stay core in `routers/app_passwords.py`,
   CalDAV has its own root), `apps` (client apps), `gezichten` (faces + search by image; people
   themselves stay core) and `tools` (Tools on the server: PDF, convert, archives, OCR, translate; the
   limits are in `app/toolslots.py` in the core; `vertalen-lokaal` requires it) (AI upscaling: the four
   routers of `arr_upscale.py`; off = the upscaler gets 404 and waits). See per feature the "As a
   plugin" section in docs/iptv.md and docs/sport.md; YouTube: router + task `app.youtube.subs:serve`
   (only with YOUTUBE_URL); Lidarr: the admin routes in admin_arr.py with `plugins.require("lidarr")`
   and the round in `arr/engine.py` only when on.
10. **Cameras** (`camera`, built in, **off** by default, 7-12): motionEye replacement. The recorder
    runs separately (`infra/camera`, arm64), with the recordings on its own disk; the plugin relays and
    reports motion. See `docs/camera.md`.
11. **Website monitoring** (`websites`, built in, on, 7-12): replaces changedetection.io, works with
    the changedetection.io Chrome extension. Migrations 0046 and 0076, task `app.websites:loop`. See
    `docs/websites.md`.
12. **Transfer** (`overdracht`, built in, on, 7-12): the Gokapi replacement. Sending files with a
    download link (maximum number of downloads, expiry, password, log) and receive links; no size
    limit. Migration 0048. See `docs/overdracht.md`.
13. **Home** (`thuis` + `thuis-voertuigen`, `thuis-planten`, `thuis-inventaris`, `thuis-onderhoud`,
    `thuis-kosten`, `thuis-recepten`, `thuis-documenten`, `thuis-verbruik`; built in, on, 7-12):
    replaces LubeLogger, Plant-it, Homebox and Mealie, with reminders through notifications/ntfy and
    the "Thuis" calendar. Vehicles and plants can be shared with housemates.
    Migrations 0049 and 0077. See `docs/thuis.md`.
14. **Network testing** (`netwerk-snelheid`, `netwerk-sitecheck`; built in, on, 7-12): a speed test
    to the server (like OpenSpeedTest) and a site check from the server (like Web-Check). Table
    `net_result` from migration 0049. See `docs/netwerk.md`.
15. **Conversations** (`gesprekken`, built in, on, 7-12): chatting and calling (WebRTC) like WhatsApp
    or Nextcloud Talk, with the Android app; own TURN server in `infra/turn`. Migration 0050, task
    `app.gesprekken:loop`. See `docs/gesprekken.md`.
16. **Compatibility with other apps** (e.g. Nextcloud): research only, see
    `docs/plugins-nextcloud.md`.
17. **QR codes** (`qr-codes`, built in, on, 7-12): a QR code generator on /qr (link, Wi-Fi, contact,
    e-mail, sms, phone, location, appointment; colours, style, logo; SVG/PNG up to 4096 px or in
    Files). No migration. See `docs/qr.md`.
18. **Shopping** (`boodschappen`, built in, on, 7-12): shared shopping lists per store aisle (live for
    every member), with quantities and suggestions. Takes over the list from Home → Recipes through the
    `shopping_add` hook. Migration 0052. See `docs/boodschappen.md`.
19. **Diagrams** (`diagrammen`, built in, on, 7-12): a Visio alternative in Studio (flowcharts, org
    charts, network diagrams; orthogonal connectors, pages, reading draw.io, SVG/PNG). Browser only,
    no server code and no migration. See `docs/diagrammen.md`.
20. **Signing** (`ondertekenen`, built in, on, 7-12): replaces LibreSign. Signing PDFs with the eID
    (Web eID in the browser, a qualified PAdES signature, timestamp via the `tsa_url` option) or a drawn
    signature (2400 px, 600 dpi, transparent; Files → Signatures) placed freely on the pages; verifying
    signatures. A message with download links when the eID software or Web eID is missing. New
    dependency pyHanko (only in the own worker process `app/ondertekenen/work.py`). No migration. See
    `docs/ondertekenen.md`.
21. **OPNsense** (`opnsense`, built in, on, 7-12, administrators only): the firewall config through the
    OPNsense API (key and secret as plugin options), scheduled versions (option `interval_hours`,
    default 24; `keep`, default 60; pinned = never cleaned up), compare, import (also an encrypted
    export), download (also encrypted like OPNsense) and restore: through the API (a version OPNsense
    still has) or fully with user name and password (like Restore in the web interface). Menu
    **Network → OPNsense**. Migration 0055 (`opnsense_backup`, the XML encrypted). See
    `docs/opnsense.md`.
22. **Find device** (`toestel-zoeken`, built in, on, 7-12): find my device with the Android app (0.4.0,
    Sync tab). The phone reports its location every 15, 30 or 60 minutes; the page /toestel-zoeken
    (menu Tools, Network & systems) shows it on a map (tiles through the server, option `tiles_url`)
    with the route, makes the phone ring (also on silent, with a message), stops and asks for a new
    location right away. *Directly reachable*: an open connection (SSE) for commands within seconds.
    Own key per device. Migration 0057, task `app.toestel.service:loop`. See `docs/toestel-zoeken.md`.
23. **Browser** (`chromium`, built in, **off** by default, 7-12, administrators only): one Chromium
    that keeps running in a container (`infra/browser`, linuxserver/chromium with Selkies), continue
    in the same session from anywhere, full screen like the Proxmox console. On an **own address**
    (option `address`, hook `own_host`): the platform puts everything there behind its login (ticket,
    then a cookie for that address) and logs in to the container with basic auth. Page **More →
    Browser**. 8-12: opens in a window of its own over the whole screen; a desktop with Thunar (the NAS
    over smb://, extracting zips) and own extensions from the Extensions folder (`infra/browser/init`).
    No migration. See `docs/browser.md`.
24. **AI assistant** (`assistent`, built in, **off** by default, 7-12): a chatbot (button top right,
    next to the notifications) that looks along with the page (text, selection, open file) and helps
    through the platform's own API, with Allow on every change. Runs on the existing Ollama server with
    the model already loaded there (never another one, keep_alive never shorter); if nothing is
    loaded, the "Load model" button loads the same model with an estimated progress. Queue, timeouts
    and pause windows for the shared GPU. No migration. See `docs/assistent.md`.
    **Jarvis** (`jarvis`, built in, **off** by default, 13-12; requires `assistent`): the assistant
    with voice, hands-free. Own main tab (menu `jarvis`), microphone button in the bar, wake word,
    reading aloud, yes/no on a confirmation, NL + EN. Speech through the own speech service
    `infra/spraak` (whisper.cpp + Piper on the CPU, no GPU). No migration, nothing stored. See
    `docs/jarvis.md`.
25. **Budget** (`budget`, built in, on, 7-12): replaces Actual Budget. Envelope budget per month,
    accounts with transactions (split, transfers, reconcile), bank files (CSV, OFX, QIF, CAMT.053),
    rules, scheduled transactions (also from Home → Fixed costs), reports and importing from Actual's
    zip. Migration 0051, task `app.budget.schedules:loop`. See `docs/budget.md`.
26. **Web scraper** (`webscraper`, built in, on, 7-12): replaces Harvester. Jobs that take items from
    pages (CSS selector, XPath or JSON path per field, regex), also the next pages and detail pages,
    every so often; sees what is new, changed or gone. Suggestions for items and fields, export (CSV,
    JSON), feed (RSS, JSON Feed), webhook, notification. On top of the Website monitoring selectors.
    Migration 0054, task `app.scraper:loop`. See `docs/webscraper.md`.
27. **Tasks** (`taken`, built in, on, requires `agenda`, 7-12): replaces Microsoft To Do. My day (with
    suggestions), Important, Planned, Assigned to me, own and shared lists in groups, steps, reminders
    (bell, ntfy, mail), due dates, repeating, categories, assigning, attachments (in Files/Taken) and
    notes. Lists are calendars with only tasks (VTODO), so Tasks.org and Thunderbird sync along.
    Importing from Microsoft To Do (sign in with a code) or from JSON, CSV and iCalendar. No migration,
    task `app.taken.herinneringen:loop`. See `docs/taken.md`.
28. **Books** (`boeken`, built in, on, 7-12): replaces Readarr. Books libraries (a folder per author
    and per book; copies in the cluster per library), monitoring authors and books from Open Library,
    searching (Prowlarr, The Pirate Bay) and downloading (qBittorrent) missing e-books and audiobooks
    automatically, picking a release yourself, Wanted, Activity, Calendar, downloading files and
    importing from Readarr. Migration 0056, task `app.boeken.engine:loop`. 13-12 (migration 0065,
    table `book_read`): reading EPUB in the browser, listening in the music player (continuing where
    you were, own speed), My books (status, stars, dates, importing from Goodreads or StoryGraph), an
    OPDS catalogue for e-reader apps (app password), mailing to your e-reader (plugin Mail) and a
    notification on a new book by a monitored author. See `docs/boeken.md`.
29. **Workouts** (`workouts`, built in, on, 8-12): replaces wger. The Workouts tab in Sport (next to
    Activities of the `sport` plugin; each on or off separately): exercises (56 standard and own),
    routines per day, workouts with sets, reps, weight and RIR (saved automatically, with what you did
    last time), progress and records per exercise (estimated 1RM), body weight and importing from wger
    (API key) or a csv. Migration 0058. 13-12 (migration 0063): muscles and muscle map, supersets,
    progression, templates, gym mode with rest timer and plates, calendar, statistics, trophies, body
    measurements, progress photos, kg/lb, export. See `docs/workouts.md`.
30. **Weather** (`weer`, built in, on, 8-12): replaces the separate weather app. Open-Meteo (free,
    without key) behind an adapter layer, radar from RainViewer and warnings from MeteoAlarm, all
    server side from a cache that task `app.weer.dienst:loop` refreshes. Page `/weer` (Home), tile on
    Start, notifications with problem ID, advice for Home. No migration (setting `weer:*`). See
    `docs/weer.md`.
31. **Extra subtitle sources** (`ondertitelbronnen`, built in, on, 8-12): next to OpenSubtitles (core)
    also Podnapisi, Addic7ed via Gestdown (series) and SubDL (free API key) through the
    `subtitle_source` hook point (`app/arr/bronnen/`, the choice in `app/arr/subsource.py`). No
    migration. See `docs/ondertitels.md`.
32. **Status address in the LAN** (`statusadres`, built in, on, 8-12):
    `GET /api/v1/status/opensubtitles` without login, only from the own network, for the "API keys and
    usage" tile of an own homepage: today's OpenSubtitles counters (cached, never the key or the
    account). No migration. See `docs/statusadres.md`.
33. **Navigation** (`navigatie`, built in, OFF by default, 8-12): our own GPS. OpenStreetMap map
    (MapLibre, vector tiles from the Protomaps world map, cut per region and served locally), routes for
    car, bike and on foot through our own routing server (Valhalla, `infra/valhalla`) and traffic info
    from the Flemish Traffic Centre (DATEX II, adapter layer per country). Regions are installed in
    Beheer → Plugins → Navigation. No migration, no task. See `docs/navigatie.md`.
34. **Downloader** (`downloader`, built in, on, 13-12): replaces pyLoad. Paste links or a link list; to
    a folder in Files or to your own pc. http(s) and ftp(s) resumable and in chunks, videos through the
    YouTube helper (yt-dlp), torrents through Media → Torrents. Ticks for ClamAV (plugin virusscan) and
    extracting (plugin tools). Archive passwords, download hours and Click'n'Load. Migrations 0062 and 0079, task `app.downloader.service:loop`, own folder
    `downloader`. See `docs/downloader.md`.
35. **Print server** (`printserver`, built in, **off** by default, 13-12): sharing printers on the
    network with IPP/IPPS, AirPrint and Mopria (mDNS), LPD, raw 9100-9109 and SMB print shares (hook
    `smb_printer`), per printer a driver (driverless, from the list, own PPD, generic or raw) and who
    may print on it. CUPS (drivers) runs in a container of its own (`infra/printserver`, only a Unix
    socket); the front door is our own code. Page **Tools → Printers**, right-click **Print…** in
    Files. No migration (setting `printserver`), task `app.printserver.serve:serve`. See
    `docs/printserver.md`.
36. **Nutrition** (`voeding`, built in, on, 13-12): the nutrition part of wger, Nutrition tab in Sport.
    Diary with totals against goals, foods (own, Open Food Facts, barcode), plans with goals and fixed
    meals, overview, importing from wger. Migration 0064. See `docs/voeding.md`.
37. **Disk usage** (`schijfgebruik`, built in, on): replaces QDirStat. A map of the space your files
    take, the largest files and folders, usage per type and age, removing older versions, and for
    administrators the disk of the server. No migration, no task. See `docs/schijfgebruik.md`.
38. **Watch statistics** (`kijkstatistieken`, built in, on): replaces Tautulli. Every play of a film,
    episode or video, with charts, history and export. Migration 0082, task
    `app.kijkstatistieken:loop`. See `docs/kijkstatistieken.md`.
39. **Translate for other apps** (`vertaal-api`, built in, **off** by default): the API of LibreTranslate
    under `/api/v1/tools/libretranslate`, with an app password as the key. No migration, no task. See
    `docs/tools.md`, part 3.
40. **Energy** (`energie`, built in, **off** by default): solar, use in the house and the grid in one
    picture, read from your own Home Assistant (REST API, read-only, the token as a plugin secret). The
    admin chooses the sensors on the page; a value that is too old is never shown as the current one.
    No migration (setting `energie:config`), no task. See `docs/energie.md`.

## Deliberately not

- No uploading of third-party plugins with their own Python or JavaScript code: that would give every
  administrator full access to the server and break the CSP. Whoever wants a new plugin builds it in
  the repo.
- A module that was already imported stays in that process's memory after switching off (Python
  cannot cleanly undo an import). After the next restart it is gone too.
