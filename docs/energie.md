# Energy (plugin `energie`)

Solar, use in the house and the grid in one picture, read from your own Home Assistant. Code:
`api/app/energie/`, `api/app/routers/energie.py`, `web/src/energie/`. Tests:
`api/tests/test_energie.py`, `web/src/energie/energie.test.ts`.

## Rules

- **Plugin**: Admin → Plugins → Energy, **off by default**. Off = no routes, and the page is an
  own chunk. Page `/energie` (Home → Household). The house has one installation: every signed-in
  user sees it, only an admin sets it up.
- **Read-only**: the plugin only sends `GET` requests to Home Assistant (`/api/states` and
  `/api/states/<entity_id>`). It changes nothing there and calls no service.
- **The token is a plugin secret**: the address and a long-lived access token are settings of the
  plugin. The token is sealed in the database like every plugin secret and never goes back to the
  browser. Changing the address asks for the token again. Create a token just for this plugin
  (Home Assistant: your profile → Security → Long-lived access tokens), so that it can be
  withdrawn on its own.
- **Everything server-side**: the browser only talks to the platform, never to Home Assistant.
- **Never an old number as the current one**: see "Fresh values".

## Which sensor plays which part

The admin chooses on the page (Settings); every option shows the value and unit the sensor has at
that moment. Stored in setting `energie:config` (no migration).

| Part | Sensor | Unit |
|---|---|---|
| `afname_vermogen`, `injectie_vermogen` | power from and to the grid now | W, kW |
| `zon_vermogen` | power of the inverter now | W, kW |
| `kwartier` | average of the running quarter hour, as the meter reports it | kW |
| `maandpiek` | highest quarter hour of this month, as the meter reports it | kW |
| `afname_teller`, `injectie_teller` (+ `_nacht`) | counters of the meter | kWh, Wh |
| `zon_teller` | total or daily yield | kWh, Wh |

Without a sensor for injection, a negative `afname_vermogen` counts as injection (one sensor for
the net flow). The picture of now uses the three power sensors; the counters and the two peak
sensors are for the other parts of the plugin.

## The picture of now

`GET /api/v1/energie/nu` reads the chosen sensors from Home Assistant, at most once every 5
seconds per process, however many people watch. The page asks again every 10 seconds, and not
while its tab is hidden.

- solar = `zon_vermogen`
- use in the house = solar + import − injection (never below zero: the sensors are not read at the
  same instant)
- the headline says whether you import or inject, and how much

## Fresh values

A number is only shown while all of this holds:

1. The server answered the page less than 35 seconds ago. If a request fails, the numbers of the
   previous answer go off the screen at once.
2. Home Assistant answered the server just now. If it cannot be reached, refuses the token or
   gives an error, there are no numbers at all (`status: "onbereikbaar"`).
3. The sensor has a number (not `unavailable` or `unknown`) in a unit that fits its part.
4. The value is at most "too old after" seconds old (default 300), measured on the clock of Home
   Assistant itself (the `Date` header of its answer), so two clocks that differ do not matter.

When a sensor fails 3 or 4, its number and every number that depends on it (use in the house) is
left out, and the page says which part has no fresh value, since when, and what the last value
was.

**What "old" can mean over the REST API.** Home Assistant tells when a value last changed
(`last_updated`). Its answer also has `last_reported`, the last time the sensor reported at all,
but Home Assistant keeps the answer for a state in a cache and does not renew it when a sensor
reports the same value again (checked against Home Assistant 2026.2.3 in a test installation).
The plugin takes the latest moment it is given, which is never later than the truth. So a value
that simply stays the same looks old. Two settings cover the two cases where that is normal:

- **Import, injection and the peaks come from the same meter** (on by default). At night the
  injection is 0 kW for hours, and the monthly peak stays the same for days. Such a value counts
  as current while at least one other sensor of the meter has a fresh value. When the whole meter
  goes silent, none of its values count.
- **Without sun the inverter reports nothing or stays at 0 W: count that as 0 W** (off by
  default). With it, an inverter that is `unavailable` or has been at exactly 0 W for longer than
  the limit counts as 0 W, and the page says that the 0 W is assumed. An old value other than 0
  is never assumed: an inverter that stopped reporting at 1800 W shows "no fresh value".

## Not in this plugin

Cameras, and anything that writes to Home Assistant. The plugin Energy use (`thuis-verbruik`) is
separate: it keeps meter readings per user and has its own address and token.
