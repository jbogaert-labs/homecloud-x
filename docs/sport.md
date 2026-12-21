# Sport: the Strava replacement (replaces Endurain)

An own sports tracker inside the platform: your activities from GPX, TCX and FIT files, or entered
by hand, with an elevation filter for when the GPS drops out. Built ourselves (no code from
Endurain or other projects), without new dependencies: only the Python standard library and the
existing web app.

## What it does

- **Import** on `/sport` with the Import button or by dragging files onto the page: GPX, TCX, FIT,
  `.gpx.gz`/`.tcx.gz`/`.fit.gz` (like Strava's bulk export) and a **zip** with a whole export
  (Strava, Endurain, Garmin, FitTrackee: all GPX/TCX/FIT in it). In **Files** you can select own
  GPX/TCX/FIT/zip files and choose "Import into Sport".
- **FIT** (13-12): own reader in `api/app/sport/fit.py` (no library), following the public
  description of the format: points (location, altitude, heart rate, cadence, power), the pause
  button, sport and sub sport, the totals and the device's calories. A FIT or TCX **without
  location** (rollers, treadmill, pool) becomes an activity without map with the device's totals.
- **Enter by hand** (13-12): button "Enter by hand" (`POST /api/v1/sport/activities`): sport,
  start, duration, distance, elevation gain, heart rate, calories. Without map; the numbers stay
  editable ("Edit numbers"). An activity with a route computes its numbers from the points (422
  `sport_has_track` on editing).
- **35 sports** in groups (running, cycling, walking and mountains, winter, water, other), with
  the sports of FitTrackee and Strava in it (trail, treadmill, gravel, mountain bike, e-bike,
  indoor cycling, cross-country skiing, skating, open water, kayak, sup, triathlon, padel, ...).
  The list is in `api/app/sport/track.SPORT_INFO` (standstill speed, pace or km/h, family of best
  efforts) and `web/src/sport/api.ts` (`SPORT_GROUPS`). Best efforts share a family: a trail run
  and a treadmill run count towards running; an e-bike not towards cycling. Importing the same
  file twice gives no second activity (sha256 of the content).
- **Overview**: distance of the last 12 weeks and per month, totals per sport, your best efforts
  (running: 400 m, 1 km, 1 mile, 5 km, 10 km, half and full marathon; cycling 5 to 100 km;
  walking 1, 5 and 10 km), and the list of activities with a small map of the route. Filter by
  sport, year and name.
- **Activity**: distance, moving time and total time, pace or speed, top speed, ascent and
  descent, altitude, heart rate, cadence and power (when the file has them); the map, the
  elevation profile (with the raw GPS altitude as a dotted line), splits per kilometre, best
  efforts and notes. Change name and sport, download the original, delete.
- The sport comes from the file (`<type>` in GPX, also Strava's numbers; `Sport` in TCX),
  otherwise from the speed. The name from the file, otherwise like Strava: "Morning run", "Evening
  ride".

## Gear (13-12)

`/sport/uitrusting` (button "Gear" on Sport; `app/sport/gear.py`, `app/routers/sport_gear.py`,
migration `0061`): shoes, bike, bike trainer, kayak, skis, snowshoes, racket, board, paddle,
skates or other (FitTrackee's kinds). Per item:

- an **odometer**: what was already on it ("Already done") plus the distance of all linked
  activities, with the time, the count and the last time;
- **default for** sports: a new activity (import or entered by hand) of that sport gets the active
  items automatically;
- a **limit** (for example 700 km): one notification in the bell (kind `gear`) when the total goes
  over it, and "Replace?" on the card; another limit gives a notification again;
- **retired**: stays with old activities, no longer default.

On an activity: "Choose gear" (several possible, like FitTrackee 1.2). On Sport you filter the
list on an item (`?gear=<id>`). Deleting an item removes it from the activities; those stay.

## The elevation filter

`api/app/sport/elevation.py` (explanation at the top of the file). In short:

1. An altitude that is missing or impossible (below -450 or above 9000 m) is invalid.
2. A **jump** (more than 15 m and faster than 5 m/s vertically between two points) cuts the track
   into pieces.
3. From the piece whose connecting chain lasts longest, the filter goes both ways: a piece counts
   when it connects to the last good piece (difference at most 20 m or a gradient of 30 % over
   the distance covered). The drop to 0 and the jump back do not connect and fall away; a real
   climb during a dropout of a few minutes stays.
4. What falls away is filled in on the straight line (over the distance) between the good points.
5. Smoothing over 25 m on each side (twice), then ascent and descent with a threshold of 3 m.

The filter is on per activity; turn it off (switch under the elevation profile) when your watch
has a barometer and the altitudes were already good. Everything is then recomputed from the raw
points; the original is kept. The filter uses no external elevation model (Strava does): that
would need an external source.

Also: loose GPS location jumps (there and back faster than 180 km/h) are removed, points with a
time that goes backwards too. Moving time only counts where you go faster than a threshold per
sport (for example 0.7 m/s for running), measured over ±5 seconds.

## Map background

By default the route is on a grid and **nothing** goes to another server (like the photo map). An
admin can set a tile source on `/sport` with **Map settings**, for example
`https://tile.openstreetmap.org/{z}/{x}/{y}.png` with the attribution "© OpenStreetMap
contributors". The browser then asks the app for the tiles (`/api/v1/sport/tiles/z/x/y`); the
server fetches each tile once and keeps it for 30 days in `<data>/cache/sport-tegels/` (a cache,
may be removed; not needed in the backup). The tile source only sees the server, never who is
watching. In a cluster each node has its own cache.

## Storage

One table, `sport_activity` (migration `0021`): the numbers per activity, the raw points compact
(zlib) and the original file (zlib). Migration `0060` (13-12) adds `calories`, `meta` (what an
import brought along) and `ext_id` (the activity in another app, for FitTrackee); an activity
without file has `source_fmt` "manual" and 0 points. Only the owner sees their activities; a
guest has no Sport. Deleting an account removes its activities too. A downgrade below 0021 erases
all activities (`app.cli db-downgrade` warns).

## API

See the docstring of `api/app/routers/sport.py`: import (raw body with `X-File-Name`),
import-files, activities (list with cursor, detail, PATCH, DELETE, file), stats, records, config
and tiles.

## From Endurain to Sport

Endurain (CT 133) is gone. If you still have an export or the GPX files: put them as a zip in
Files or drag the zip onto `/sport`. A Strava bulk export (`activities/*.gpx.gz`, `*.fit.gz`) also
works directly, FIT files included.

## From FitTrackee to Sport (13-12)

`/sport` → **From FitTrackee**: address, e-mail address and password of your FitTrackee account.
The import runs on the server (`app/sport/fittrackee.py`, routes in
`app/routers/sport_fittrackee.py`: `POST`/`GET /api/v1/sport/fittrackee`); the window shows the
state and may be closed. The password only goes to FitTrackee and is stored nowhere.

- Workouts with a file: the original GPX/TCX/FIT (KML/KMZ or broken: FitTrackee's GPX). If the
  same file was already there (an earlier zip import), that activity is completed.
- Workouts without file: an activity without map with FitTrackee's numbers.
- Title, sport, description + private note (in the notes), calories, the weather (meta) and the
  gear (with default per sport). Sport computes the km per gear item itself.
- Photos: in Files, `Sport/FitTrackee/<date> <title>`, and visible on the activity.
- Importing again duplicates nothing (ext_id `fittrackee:<id>`); what you changed in Sport stays.
- Not: followers, comments, likes and visibility (Sport is only for yourself).

Only turn off FitTrackee when the counts in the window match FitTrackee.

## Not yet

- KML/KMZ (FitTrackee can; the FitTrackee import takes the GPX FitTrackee makes for it).
- Elevation correction with an elevation model (DEM).
- Segments, heatmap of all routes, linking with Garmin/Strava accounts.

## As a plugin (6-12-2026)

Sport is the built-in plugin `sport` (`api/app/plugins/catalog.py`, docs/plugins.md): installed
and on by default. Turning it off in **Admin → Plugins**: no routes any more (`/api/v1/sport/*`,
also the map tiles), no menu item, no right-click → Import into Sport; `/sport` says Sport is off.
The activities (migration 0021) stay and are back after turning it on, without restart.
