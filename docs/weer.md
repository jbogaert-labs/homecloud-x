# Weather (plugin `weer`)

Replaces the separate app weer.example.com (React dev server on docker-host:8050). Specification
from Jonas, 8/12/2026. Code: `api/app/weer/`, `api/app/routers/weer.py`, `web/src/weer/`. Tests:
`api/tests/test_weer.py`.

## Rules

- **Plugin**: Admin → Plugins → Weather. Off = no routes, no task, no tile, no extra load time
  (the page, the radar, the tile and the Home parts are own chunks).
- **Performance**: a page or the Start tile only reads the server cache (setting `weer:*`, plus
  `MEM_S` = 20 s in the memory of each process). Not a single call to a weather service when a
  page opens. Exceptions, always after a click: searching for a place, a searched place that is
  not in the cache yet (`ophalen=1`), and a radar image that is not in memory yet.
- **No key**: Open-Meteo is free and keyless (non-commercial, well under 10,000 calls per day).
  The key of the old app (OpenWeatherMap, someone else's) is NOT used. Another source = a new
  class in `app/weer/bron.py` (`BRONNEN`), with an optional key in the plugin settings (kind
  `secret`, never to the browser).
- **Everything server-side**: the browser only talks to media.

## Sources and refreshing

| Block | Source | Every |
|---|---|---|
| now + hourly (24 h back, 48 h ahead) + per quarter hour (3 h) | `api.open-meteo.com` | 15 min |
| 14 days + yesterday | `api.open-meteo.com` | 60 min |
| air quality, pollen | `air-quality-api.open-meteo.com` | 60 min |
| warnings Belgium | `feeds.meteoalarm.org` | 10 min |
| radar index | `api.rainviewer.com`, images `tilecache.rainviewer.com` | 10 min |
| searching places | `geocoding-api.open-meteo.com` (`language=nl`) | on search, 24 h in memory |

The task runs every minute on one node (singleton `weer`) and only refreshes locations that
someone has as default or favourite, plus the plugin's default location (Schendelbeke). Locations
rounded to 2 decimals. If a source fails, the last good data stays up to 24 h, with "last updated
at …"; an outage of a source is not a weather notification (that is infra, via CF).

**Firewall**: the CTs must reach `api.open-meteo.com`, `geocoding-api.open-meteo.com`,
`air-quality-api.open-meteo.com`, `api.rainviewer.com`, `tilecache.rainviewer.com` and
`feeds.meteoalarm.org` (https, 443).

**RainViewer, free plan since 1/1/2026**: only the past (~2 hours, every 10 minutes), zoom at most
7, only colour scheme Universal Blue, 100 calls per minute per IP, personal use, with
attribution. Per frame the server stitches the 256 px tiles at zoom 7 around the place into one
512 px image with the place in the centre; the web app draws the country borders of its own world
map (`/kaart/`) under it. No map library and no external tiles.

## Warnings and notifications

- MeteoAlarm feed of Belgium, filtered on the province of the location (from the geocoder,
  otherwise the nearest province; adjustable in Settings). Schendelbeke = East Flanders.
- Problem ID `weer:<location>:<kind>:<start date>` (ntfy `sequence_id` `media-weer-...`):
  notification at the start, update on a colour change, "Resolved" (priority 1, tag `opgelost`)
  after the end or when it has not been forecast for an hour. Priority red 5, orange 4, yellow 3,
  own thresholds 3, morning summary 2 (optional, off by default).
- Own thresholds per user: frost (coming night, < 0 °C), gusts > 75 km/h, > 10 mm rain in 3 h,
  > 30 °C.
- Who: every user who saved Weather settings (with notifications on), and the admins.

## Start tile and API

Tile "Weather" on Start (by default for whoever has not changed their Start yet; otherwise add via
Edit): icon, temperature, description, min/max, rain within the hour, coloured border on a
warning. Same data: `GET /api/v1/weer/huidig` (for the homepage and the Android app). Health
(without login, for CF/Zabbix): `GET /api/v1/weer/gezondheid` → `status` ok/traag/fout and per
source `ok_at`, `age_s`, `error`. All routes: header of `api/app/routers/weer.py`.

## Home

Only from the weather cache, only when the Home part is on (`app/weer/thuis.py`): plants
(frost/heat for outdoor plants, skip watering after ≥ 5 mm), home maintenance (first good day for
outdoor work), vehicles (scrape windows), waste calendar (storm the evening before a collection:
notification at 18:00), usage (degree days 16.5 °C and sun hours per day, under Home → Usage).

## Finishing (Jonas)

When the plugin is live and tested: let NPM host 89 `weer.example.com` redirect to `/weer` in
media (or remove it) and stop the old container on docker-host.
