# The API for scripts

Everything the web app does goes via the same HTTP API: what you can do in the browser you can
also do with a script. This page is a short tour; the complete list with every field is in the
built-in documentation:

- **https://media.example.com/api/docs**: all endpoints, to view and try out;
- **https://media.example.com/api/openapi.json**: the same description as OpenAPI 3, for a
  generator or Postman.

At the top of each file in `api/app/routers/` there is also a short list of what that file does.

In the examples `$P` stands for the address (`https://media.example.com`, or `http://<ip>` in the
LAN) and `$T` for your token. They use `curl` and `jq`.

## Logging in

The API works with a **token** (Bearer). You get one with your e-mail address and password:

```sh
P=https://media.example.com
T=$(curl -s "$P/api/v1/auth/login" -H 'Content-Type: application/json' \
  -d '{"email": "you@example.org", "password": "...", "device": "my script"}' | jq -r .access_token)
curl -s "$P/api/v1/auth/me" -H "Authorization: Bearer $T" | jq .
```

- When **two-step verification** is on, also put `"code": "123456"` (from your authenticator
  app) in the JSON; without code you get `401 totp_required`.
- The token works for a quarter of an hour (`expires_in`, in seconds). The answer also contains a
  `refresh_token`: with it you get a new pair without password, and each refresh token works only
  once:

  ```sh
  curl -s "$P/api/v1/auth/refresh" -H 'Content-Type: application/json' \
    -d "{\"refresh_token\": \"$R\"}"
  ```

- The login appears under **Account → Sessions** with the name from `device`; that is also where
  you revoke it. An admin who blocks your account invalidates every token right away.

**App passwords** (Account → Apps and sync) are for WebDAV, CalDAV and CardDAV, not for this API.
For a script that only moves files back and forth, WebDAV is often the simplest (see the bottom).

## Errors

An error always has the same shape, with a fixed `code` to test on in your script and a `message`
for humans (in the user's language):

```json
{"detail": {"code": "name_taken", "message": "Er staat al iets met die naam", "params": {"name": "plan.txt"}}}
```

Common: `401` (token expired: refresh), `403 not_yours` / `forbidden`, `404 not_found` (also when
you may not see something), `409` (something changed meanwhile, or the name already exists),
`422 invalid_input` (with `params.field`), `429 rate_limited` (wait `Retry-After` seconds).

## Files

Every folder and file has an id (a UUID). You start at your home folder:

```sh
H="Authorization: Bearer $T"
ROOT=$(curl -s "$P/api/v1/files/root" -H "$H" | jq -r .id)

# What is in it (per page; ?after=<next> for the next one)
curl -s "$P/api/v1/files/$ROOT/children" -H "$H" | jq '.children[] | {id, name, kind}'

# Create a folder
MAP=$(curl -s "$P/api/v1/files/$ROOT/folders" -H "$H" -H 'Content-Type: application/json' \
  -d '{"name": "Scans"}' | jq -r .id)

# Upload (conflict=rename, replace or fail when the name already exists)
curl -s -X PUT "$P/api/v1/files/$MAP/upload?name=invoice.pdf&conflict=replace" -H "$H" \
  --data-binary @invoice.pdf | jq .id

# Download
curl -s "$P/api/v1/files/<id>/content" -H "$H" -o invoice.pdf

# Rename or move, and delete (to the trash)
curl -s -X PATCH "$P/api/v1/files/<id>" -H "$H" -H 'Content-Type: application/json' \
  -d '{"name": "invoice-2026.pdf", "parent_id": "<other folder>"}'
curl -s -X DELETE "$P/api/v1/files/<id>" -H "$H"
```

Search (name, content, photos): `GET /api/v1/search?q=invoice&limit=30`.

## Sharing

```sh
# With someone on the platform (permission read or write); that person's id you find
# with GET /api/v1/directory?q=eva (users[].id)
curl -s "$P/api/v1/files/$MAP/shares" -H "$H" -H 'Content-Type: application/json' \
  -d '{"user_id": "<id of Eva>", "permission": "read"}'

# A public link, optionally with password and end date
curl -s "$P/api/v1/files/$MAP/links" -H "$H" -H 'Content-Type: application/json' \
  -d '{"permission": "read"}' | jq -r '.link.url'   # /s/<token>, after $P

# Everything you share, and what is shared with you
curl -s "$P/api/v1/shares" -H "$H" | jq .
curl -s "$P/api/v1/shared-with-me" -H "$H" | jq .
```

## Activity and comments

```sh
# Who did what, newest first; ?folder=<id> for one folder, ?who=others, ?action=created
curl -s "$P/api/v1/activity?who=others&limit=20" -H "$H" | jq '.items[] | {at, actor_name, action, name}'

# Read and write comments on a folder or file; @Name mentions someone who sees it
curl -s "$P/api/v1/files/$MAP/comments" -H "$H" | jq '.comments[] | {author_name, text}'
curl -s "$P/api/v1/files/$MAP/comments" -H "$H" -H 'Content-Type: application/json' \
  -d '{"text": "New scans are in, @Eva"}'
```

At most 30 comments per minute per user (`429 rate_limited`).

## Calendar and tasks

```sh
# Appointments in a period (at most 62 days, with time zone); recurrences are listed per
# occurrence, &birthdays=true adds the birthdays from your contacts
curl -s -G "$P/api/v1/agenda/events" -H "$H" \
  --data-urlencode start=2026-12-01T00:00:00+01:00 --data-urlencode end=2027-01-01T00:00:00+01:00 \
  | jq '.[] | {summary, starts_at, all_day}'

# Your calendars and address books (with their id)
curl -s "$P/api/v1/agenda" -H "$H" | jq '.calendars[] | {id, name}'

# Create an appointment
curl -s "$P/api/v1/agenda/events" -H "$H" -H 'Content-Type: application/json' -d '{
  "calendar_id": "<id>", "summary": "Dentist",
  "start": "2026-12-14T09:00:00+01:00", "end": "2026-12-14T09:30:00+01:00"}'

# Tasks: list, new, tick off (If-Match: the etag from the list)
curl -s "$P/api/v1/agenda/tasks" -H "$H" | jq .
curl -s "$P/api/v1/agenda/tasks" -H "$H" -H 'Content-Type: application/json' \
  -d '{"calendar_id": "<id>", "summary": "Bins outside", "due": "2026-12-02"}'
curl -s -X PUT "$P/api/v1/agenda/tasks/<id>/done" -H "$H" -H 'If-Match: <etag>' \
  -H 'Content-Type: application/json' -d '{"done": true}'
```

## WebDAV, CalDAV and CardDAV (with an app password)

For rclone, a backup script or a calendar app the platform works like a Nextcloud server:

| What | Address |
|-----|-------|
| Files (WebDAV) | `$P/remote.php/dav/files/<your e-mail address>/` |
| Calendars (CalDAV) | `$P/remote.php/dav/calendars/<your e-mail address>/` |
| Contacts (CardDAV) | `$P/remote.php/dav/addressbooks/users/<your e-mail address>/` |

```sh
curl -s -u "you@example.org:<app password>" -T invoice.pdf \
  "$P/remote.php/dav/files/you@example.org/Scans/invoice.pdf"
```

rclone (type `nextcloud`) and the Nextcloud apps work with the same addresses.

## Good to know

- All times are ISO 8601; what the server returns is in UTC (`...Z`).
- A list with many items has a cursor (`next`, `after`, `before`); ask for the next page until it
  is `null`.
- Live events (new files, notifications) come as Server-Sent Events on `GET /api/v1/events`; the
  web app uses that for the bell.
- An admin also sees the `/beheer` endpoints under `/api/docs` (tag `beheer`); for an ordinary
  user they give `403`.
