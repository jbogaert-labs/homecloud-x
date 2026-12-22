# Calendar as a plugin

As of 1-12-2026, thread "Include the calendar app as a plugin". Request: include the
separate Calendar app (wger cluster, `http://192.168.1.172:5269`, with an ICS feed on `/ics`) in
the platform as a plugin (docs/plugins.md). Afterwards the maintainer/ClusterForge removes the separate
app.

The separate app has no users (one calendar), and the feed `/ics` is public without login. The maintainer
uses it in the calendar plugin of his homepage.

## 1. The plugin `agenda`

Built in (`app/plugins/catalog.py`), installed and on by default: nothing changes after the
update.

| Manifest | What |
|---|---|
| `routers` | `app.routers.agenda` (the web app, `/api/v1/agenda`), `app.routers.admin_agenda` (/beheer → Security → subscriptions), `app.routers.caldav` (CalDAV/CardDAV on `/remote.php/dav/calendars`, `/addressbooks`, `/principals` and `/.well-known/caldav|carddav`) |
| `tasks` | `app.subscriptions:loop` (subscriptions every hour), `app.reminders:loop` (reminders every minute) |

Off:

- none of those routes (404), no tasks, and `app.main` does not import the modules
  (`tests/test_plugins_kosten.py`);
- `PROPFIND /remote.php/dav/` (WebDAV root, `app/routers/dav.py`) then gives no
  `current-user-principal`: files via WebDAV and the Nextcloud apps keep working, calendar apps
  find nothing any more;
- web: /vandaag shows no appointments and tasks, /beheer → Security no subscriptions, /agenda
  says the calendar is off. The menu item stays: it is in the first load, and that kept it within
  budget (102.1 KB);
- the tables (`dav_collection`, `dav_object`, `dav_share`, …) stay: turning it on again brings
  everything back.

Tests: `tests/test_agenda_plugin.py`. In the tests `conftest.py` mounts the routes of built-in
plugins (like the lifespan at start), but not their tasks: tests call
`subscriptions.refresh_due` and `reminders.run_once` themselves.

## 2. The iCal address (feed) of a calendar

Replaces the feed `/ics` of the separate app. In /agenda → Connect → "iCal address (read only)"
you create an address per own calendar:

```
https://media.example.com/ics/<user name>/<calendar>.ics?key=<key>
```

- The user name is the part of the e-mail address before the @ (the whole e-mail address works
  too). The key is unique and finds the calendar; name and calendar must match it.
- Without login, read only: appointments and tasks, with their recurrences
  (`app/routers/agenda_feed.py`).
- The key (`dav_collection.feed_key`, migration 0042) is random (24 bytes). A wrong or missing
  key, an unknown user or calendar and a blocked user all give the same 404.
- "New address" creates a new key (the old address stops working right away); "Turn off" removes
  it. Not for subscriptions or address books.
- `ETag` on the calendar's counter: a homepage that checks every few minutes gets `304` as long
  as nothing changed.
- `?key=` is already in the list the access log masks (`app.main.SECRET_PARAMS`).
- Belongs to the plugin: off = 404.

Tests: `tests/test_agenda_feed.py`.

## 3. Taking over from the separate app

/agenda → Connect → Import and export → **"Take over from another calendar app"**, or from the
console:

```
python -m app.cli agenda-import <e-mail address> http://192.168.1.172:5269/ics [--agenda NAME]
```

(`POST /api/v1/agenda/takeover`, `app/agenda_takeover.py`.)

- Fetches the address once (the same safe fetcher as subscriptions: at most 10 MB, 20 s,
  redirects checked). An address in the own network is only allowed for an admin, or the
  console.
- Everything becomes an ordinary, editable appointment or task (no subscription). One item per
  UID: taking over again updates what changed and duplicates nothing. What disappeared in the
  source stays.
- Without a chosen calendar: an own calendar with the name from the source (`X-WR-CALNAME`) or
  "Agenda"; if it already exists, everything goes in there (so a second run lands in the same
  calendar). Or choose an existing own calendar (`calendar_id`).
- The existing import of an .ics file uses the same code (`import_text`). If the server cannot
  reach the separate app (other subnet), open `/ics` in the browser, save the file and import it
  into the calendar.

Tests: `tests/test_agenda_overnemen.py`.

## The switch (for the maintainer)

1. After the update: /agenda → Connect → Take over, with `http://192.168.1.172:5269/ics`.
2. Check that everything is there; share the calendar if needed.
3. On that calendar "Create iCal address", copy it and set it in the calendar plugin of the
   homepage.
4. Right before removing, Take over once more (fetches the latest, without duplicates).
5. ClusterForge removes the separate app.
