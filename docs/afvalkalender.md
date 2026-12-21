# Waste calendar and own iCal subscriptions

Jonas 7-12: the calendar lacked the waste calendar of the separate Calendar app
(http://192.168.1.172:5269, feed `/ics`), and he wants to follow his own ICS/iCal feeds with a
name, colour and refresh interval per feed.

## Own iCal subscriptions (plugin `agenda`)

Already existed (BACKLOG item 34, `app/subscriptions.py`). New:

- `dav_collection.refresh_minutes` (migration 0047): how often the subscription refreshes, 15
  minutes to a week; empty = every hour as before. The background job checks every 5 minutes.
- `POST /api/v1/agenda/subscriptions` takes `color` (`#rrggbb`) and `refresh_minutes`.
- `PATCH /api/v1/agenda/collections/{id}`: change name, colour and (only for a subscription)
  interval afterwards.
- Web: Calendar → Connect → "Subscribe to a calendar": colour, interval and an Edit button per
  subscription. The colour colours the events in the month.

## Waste calendar (plugin `afvalkalender`, requires `agenda`)

- `app/afval.py` talks to the recycleapp.be API (`api.fostplus.be/recyclecms/public/v1`, header
  `x-consumer: recycleapp.be`, no key): postcodes, streets, collections.
- The address becomes an ordinary subscription with
  `source_url = afval:recycleapp?zip=…&street=…&nr=…` and by default `refresh_minutes = 1440`
  (daily). `app/subscriptions.py` does not fetch such an address itself but through the plugin's
  new hook `agenda_source` (`app.afval:source`). Plugin off = the hook is gone: the old collection
  days stay, `refresh_error` says why.
- Content like the separate app: 180 days ahead from today, all-day events, the kind of waste in
  SUMMARY and CATEGORIES, a VALARM at 18:00 Belgian time the evening before (absolute TRIGGER,
  also in DAVx⁵/Thunderbird). The platform's bell gives that reminder too.
- Routes: `GET /api/v1/afval/postcodes?q=`, `GET /api/v1/afval/straten?postcode=&q=`,
  `POST /api/v1/afval`. If the first fetch fails, nothing is kept (since 8-12 also on an
  unexpected error). A half subscription from before that shows in Admin → Security as a failed
  attempt, with **Try again** and **Clean up failed attempts**
  (`api/app/routers/admin_agenda.py`).
- Web: Calendar → Connect → "Waste calendar" (own chunk `WasteCalendar.tsx`, only when the plugin
  is on).

The old feed for now: an admin can also follow `http://192.168.1.172:5269/ics` under "Subscribe
to a calendar" (only an admin may use an address in the own network).
