# Find device (plugin `toestel-zoeken`)

As of 7-12-2026. Request from Jonas ("other things to move over"): "find my device + integration
android app". Built as a plugin: the Android app reports the phone's location, the platform shows
it on a map and lets the phone ring. No Google services needed.

## What it does

Page **/toestel-zoeken** (menu **More → Find device**), for every user except guests, only the
own devices:

- **List** of your devices with their state: *Directly reachable* (the app has an open
  connection), *Reachable at the next round*, *No longer reporting* or *Turned off on the
  device*; battery and the last location (place name offline, from the own list of places).
- **Map** with the last location, the accuracy as a circle and the route of the last 24 hours or
  7 days. The tiles come via the server (cache 30 days), the browser does not talk to the tile
  server. Without map (option `tiles_url` empty): coordinates and a link to OpenStreetMap.
- **Ring**: the alarm sound at full volume, even when the phone is on silent, with vibration and
  a notification with **Stop** (also on the lock screen). Stops with *Stop* on the phone, with
  **Stop ringing** on the page or after 5 minutes.
- **Show message…**: the same, with your text in the notification (e.g. "Found it? Call 0470 …").
- **Locate now**: the phone looks for a new location right away.
- The state of each command (sent, received, ringing, done, failed) comes in live.
- Menu per device: **Rename…** and **Delete…** (with all locations; the app turns off).

## The Android app (0.4.0)

Tab **Sync → Find device**:

- **Find device on**: asks for location access (and on Android 13+ notifications), then *Allow
  all the time* (otherwise only when the app is open). Registers the device with the app's login;
  the device gets its own key (`tz_…`) and stays findable when the login expires.
- **Report location every** 15, 30 or 60 minutes (WorkManager; Android cannot do it more often
  and shifts reports a bit to save battery). **Report now** reports right away.
- **Directly reachable** (on by default): a service with a silent notification keeps a connection
  open (SSE, ping every 25 s), so a command arrives within seconds. Without it, it arrives at the
  next report. Costs a bit more battery. Turn off battery optimisation for the app (button on the
  screen), otherwise Android may stop the connection.
- The location comes from Android's LocationManager (fused from Android 12, gps, network): the
  most accurate fresh location within 30 s, otherwise the last known (at most a week old).
- What went wrong (no access, location off, no location) is shown in the app and on the page.
- Logging out or turning it **off** in the app: the platform forgets the key (the locations stay
  until you delete the device). After a restart or update of the phone everything turns on again
  by itself.

Not for iPhone (a PWA cannot report in the background) and not for the desktop app.

## Setup (Admin → Plugins → Find device)

| Option | Default | What |
|---|---|---|
| `tiles_url` | `https://tile.openstreetmap.org/{z}/{x}/{y}.png` | the tile server; empty = no map |
| `tiles_attribution` | © OpenStreetMap contributors | the attribution under the map |
| `keep_days` | 30 | keep locations for this many days (0 = only the last); the last always stays |

The plugin is on by default. Migration 0057: `find_device`, `find_location`, `find_command`.
Background task `app.toestel.service:loop` (every hour): removes old locations and lets commands
expire (ring and stop after 1 hour, locate now after 24 hours).

## API

For the web app (user login):

| What | Request |
|---|---|
| devices with their last location | `GET /api/v1/toestel-zoeken/overview` |
| register device (the app) | `POST /api/v1/toestel-zoeken/devices` → `{device, token, created}` |
| rename | `PATCH /api/v1/toestel-zoeken/devices/{id}` |
| delete | `DELETE /api/v1/toestel-zoeken/devices/{id}` |
| route | `GET /api/v1/toestel-zoeken/devices/{id}/locations?hours=24` |
| command | `POST /api/v1/toestel-zoeken/devices/{id}/commands` `{kind: ring\|stop\|locate, message?}` |
| map tile | `GET /api/v1/toestel-zoeken/tiles/{z}/{x}/{y}` |

For the device (`Authorization: Bearer tz_…`):

| What | Request |
|---|---|
| report location and state, commands back | `POST /api/v1/toestel-zoeken/device/report` |
| fetch commands | `GET /api/v1/toestel-zoeken/device/commands` |
| how it went | `POST /api/v1/toestel-zoeken/device/commands/{id}` `{status: busy\|done\|failed, detail?}` |
| open connection | `GET /api/v1/toestel-zoeken/device/stream` (`event: opdracht`, `event: uit`) |
| turned off on the device | `DELETE /api/v1/toestel-zoeken/device` |

Only the sha256 of the key is in the database. A command wakes the open connection in the same
process right away; when the API runs with more processes, the connection also checks the
database itself every 25 s.

## Testing

- API: `api/tests/test_toestel_zoeken.py` (SQLite and PostgreSQL).
- Web: `web/src/toestel/toestel.test.ts`; e2e `e2e/test_toestel_zoeken.py` (a fake phone
  registers, the page rings, stops, locates, renames and deletes).
- App: `PureTest` (reading SSE, commands, interval, best location, model name). Testing with a
  real phone: see the test list in the PR.
