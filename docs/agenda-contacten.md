# Calendar and contacts (CalDAV and CardDAV)

The platform stores calendars and address books itself, so the phone, Thunderbird and the macOS
or iOS calendar can sync with it. It is an own server (`api/app/routers/caldav.py`), not Radicale
or Nextcloud. The addresses are the same as with Nextcloud, so apps that know Nextcloud find
everything by themselves.

## Connecting

You need an **app password** (Account → App passwords). Your normal password does not work here,
so two-step verification cannot be bypassed.

| App | What to fill in |
|-----|--------------|
| DAVx⁵ (Android) | "Login with URL and user name": `https://media.example.com`, your e-mail address, the app password |
| iOS / macOS | Settings → Calendar → Account → Other → CalDAV account; server `media.example.com`. Contacts likewise with CardDAV |
| Thunderbird | New calendar → On the network: `https://media.example.com/remote.php/dav/` |

Direct addresses, when an app asks for them:

- Calendars: `https://<server>/remote.php/dav/calendars/<e-mail>/`
- Address books: `https://<server>/remote.php/dav/addressbooks/users/<e-mail>/`
- `/.well-known/caldav` and `/.well-known/carddav` redirect to `/remote.php/dav/`.

The first time a calendar "Persoonlijk" and an address book "Contacten" are ready. Apps can create
more (MKCALENDAR/MKCOL), rename them and give them a colour.

## What the server does

- Stores every appointment, task or card as the text the app sent (iCalendar or vCard), up to 1 MB
  per item.
- Syncs with `sync-collection` (only what changed since last time), plus `calendar-multiget`,
  `addressbook-multiget` and a simple `calendar-query` (per kind of component, without time
  filter).
- Guards ETags (If-Match, If-None-Match), so two devices do not simply overwrite each other's
  change, and refuses two items with the same UID in one calendar.
- Extracts start, end and title from every item for the calendar view in the web app. The web app
  computes a recurring appointment (RRULE) for the month you look at (`app/recur.py`): every day,
  week (on chosen days), month (e.g. the second Tuesday or the last Friday) or year, with an end
  date or a count, skipped occurrences (EXDATE) and an occurrence you moved in your app. The time
  stays that of the first occurrence, also after the switch to summer or winter time.

In the web app everything is on **/agenda** (account menu → Calendar and contacts): your
appointments per month, your contacts with search, and a tab Connect with the addresses to copy.

## Storage and backup

Two tables in the database (`dav_collection`, `dav_object`, migration 0028). They go into the
normal backup. Rolling back to a version before 0028 throws them away (`app.cli db downgrade`
warns about it).

## Creating appointments in the web app

On **/agenda** you can also create an appointment yourself (button **New appointment**), and
change or delete an appointment by clicking its title. The platform writes ordinary iCalendar into
the same calendar, so your phone (DAVx⁵) and Thunderbird see it at the next sync. Reminders and
other fields an app set stay; only title, times, location and description change.

A **recurring** appointment shows on every day it falls on, but you change it in your calendar
app; a **task** too. If someone changed the appointment on another device meanwhile, the web app
asks you to reload instead of overwriting that change.

## Creating contacts in the web app

On the tab **Contacts** you create a contact with **New contact**, and click a name to change or
delete it. The platform writes a vCard 3.0 into the same address book. Only name, e-mail
addresses, phone numbers and organisation change; a photo, address or birthday your phone set
stays.

## Import and export

On /agenda → **Connect** every calendar and address book has **Export** (the whole calendar as
`.ics`, the contacts as `.vcf`) and **Import** (an `.ics` or `.vcf` from Google, Outlook or
Nextcloud). The server splits the file per UID into separate items, as CalDAV and CardDAV store
them, with the time zones they use. An item without UID gets one from its content, so importing
the same file again duplicates nothing; an item with a UID that already exists is overwritten.
What does not fit (a task in a calendar without tasks) is skipped and counted. API:
`GET/POST /api/v1/agenda/collections/{id}/export|import` (at most 5000 items, 10 MB).

## Tasks

On /agenda → **Tasks** are the tasks (VTODO) from your calendars: the same as in Tasks.org (via
DAVx⁵) or Thunderbird. Add with a title and optionally a date, tick off, restore and throw away.
Ticking off sets `STATUS:COMPLETED`, `COMPLETED` and `PERCENT-COMPLETE:100` and raises
`SEQUENCE`; reminders, priority and the rest stay as the app wrote them. Open tasks first, by
date; an open task with a date in the past is red ("overdue"). API:
`GET/POST /api/v1/agenda/tasks`, `PUT /api/v1/agenda/tasks/{id}/done`,
`DELETE /api/v1/agenda/tasks/{id}` (with If-Match, 409 agenda_changed when the phone was faster).

## Subscribing to a calendar

Under **Calendar → Connect → Subscribe to a calendar** you paste an iCal address (`webcal://…` or
`https://….ics`), for example public holidays, the school calendar or that of the sports club.
The platform fetches the calendar right away and then every hour (`app/subscriptions.py`); you see
it in the web app and in your calendar app (DAVx⁵, Thunderbird) as an ordinary calendar, but read
only: CalDAV refuses writes with 403 and the web app shows no buttons to change.

- What disappears from the source disappears here too; an unchanged appointment stays the same.
- If fetching fails, the previous content stays and you see the reason under Connect.
- **Refresh now** fetches it again right away; **Unsubscribe** removes the calendar and its
  appointments.
- Safety: only `http(s)`, at most 10 MB and 20 seconds, and never an address on the server itself
  (loopback) or link-local. An address in the own network (e.g. `192.168.x.x`) may only be chosen
  by the admin, so a user cannot probe services in the LAN via the server.

API: `POST /api/v1/agenda/subscriptions {url, name?}`,
`POST /api/v1/agenda/collections/{id}/refresh` and `DELETE /api/v1/agenda/collections/{id}` (only
for a subscription).

Per user there can be at most 20 subscriptions. The admin sees them all under **Admin → Security
→ Calendar subscriptions**, with the errors at the top, and can remove one.

## Reminders

**Search**: the field **Search the calendar** above the month finds appointments and tasks by
title or location, in all months and all calendars you see (also shared ones and subscriptions).
What is still to come is first; a recurring appointment is in it once.

**Birthdays**: when a contact has a birthday (BDAY), the calendar shows it on the day itself, with
the age when the birth year is known ("Eva turns 36"); 29 February is on the 28th in an ordinary
year. The checkbox **Birthdays** next to the month turns them on or off (in this browser); Today
follows that choice.

Before an appointment starts, a notification comes in the bell (and in the app, if it is open):
by default a quarter of an hour before, or at the time of the reminder (VALARM) you set in your
calendar app, at most a day ahead. The owner gets it and everyone the calendar is shared with. No
reminder without VALARM for an all-day appointment or one from a subscription. A recurring
appointment gets one for every occurrence. Every appointment gets one, also in a cluster with
more nodes; if it moves, a new one comes for the new start (`app/reminders.py`, migration 0036).

## Sharing calendars and address books

Under **Calendar → Connect → Share calendars and address books** you share an own calendar or
address book with someone or with a group, to **read** or **edit** (table `dav_share`, migration
0035). The other gets a notification and sees the calendar:

- in the web app, in the month and at Tasks (with "from <name>" under Connect → Shared with you);
- in their calendar app as `…/calendars/<own login>/gedeeld-<id>/`, named "<calendar>
  (<owner>)". DAVx⁵ and Thunderbird find it by themselves at the next sync.

With read permission CalDAV refuses writes (403) and the web app shows no buttons; with edit
permission the other may create, change and delete appointments and tasks. Renaming or removing
the calendar stays with the owner. A subscription is always shared read only.

An address book works the same way: the other sees the contacts in the web app and in their
contacts app as `…/addressbooks/users/<own login>/gedeeld-<id>/`; with edit permission they may
add and change contacts.

Whoever got something shared removes it themselves with **Leave** under Shared with you. If the
share came via a group, the owner decides (the API then gives `via_group`).

API: `GET`/`POST /api/v1/agenda/collections/{id}/shares` (`{user_id | group_id, permission}`;
posting again changes the permission), `DELETE /api/v1/agenda/shares/{id}` and, to leave,
`DELETE /api/v1/agenda/collections/{id}/share`.
