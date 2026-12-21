# Notifications on your phone (plugin `ntfy`)

As of 6-12-2026 (updated 8-12), feature "Notification centre (ntfy)" of Jonas' planning. Own
code, no ntfy server or container: the platform itself talks like an ntfy server, so the free
ntfy app (Android via F-Droid/Play, iOS) shows the notifications of the bell (`app/notify.py`) as
push notifications, even when the web app is closed.

## Usage

1. /beheer → Plugins: "Notifications on your phone" is on by default.
2. Account → **Notifications on your phone** → Turn on. You get a server (the platform's
   address, `https://<your domain>`) and a secret topic (`p` + 32 characters), with a QR code.
3. In the ntfy app: Settings → Connection protocol → **JSON stream** (WebSocket is not possible:
   on the platform the only WebSocket is the office tunnel). Then scan the QR code (or tap "Open
   on this phone"): the app opens the topic with the right server. By hand works too: + → "Use
   another server", fill in server and topic.
4. **Send test notification** puts a notification in the bell that goes to your phone right away.

## How

| Route | What |
|---|---|
| `GET/POST/DELETE /api/v1/ntfy` | logged in: see your topic, create it (`{"renew": true}` = new), remove it |
| `POST /api/v1/ntfy/test` | test notification (kind `test`) for yourself; 409 `ntfy_off` when it is still off |
| `GET /<topic>/json` | ntfy JSON stream (one message per line), `open` and a `keepalive` every 45 s |
| `GET /<topic>/sse` and `/raw` | the same as Server-Sent Events, or only the text |
| `GET /ntfy/<topic>/...` | the same under the old path (keeps working) |
| `?poll=1&since=all\|latest\|<unix>\|<id>\|10m` | old notifications (at most 50), with poll close afterwards |

- Topics are in setting `ntfy_topics` (`{topic: user_id}`), no migration. The topic is the key
  (128 bit random); a new one invalidates the old one.
- Why also in the root (8/12): the ntfy app accepts no path in the address of its own server, and
  an ntfy link (`ntfy://<host>/<topic>?display=Platform`, plus `secure=false` with http) only
  knows host and port. The route in the root only catches `p` + 32 hex (own path converter
  `ntfytopic`), so it does not get in the way of any app page. The QR code contains that link; if
  the address for the app (own ntfy server, below) has a path, there is no QR code.
- Quiet (8/12): a **successful** backup stays in the bell, but does not go as push to the phone
  nor by mail (`notify.quiet`); a failed one does. "Backup succeeded" sometimes arrived three
  times (one per node/backup kind).
- When plugin `ntfy-client` is on too, Turn on puts the built-in server ("Media", read only) with
  your topic in Push notifications; Turn off removes it again.
- A new notification arrives immediately when it is created on the same node (`app.events`),
  otherwise within 5 s: the stream looks in `notification` with its own short session. That way
  it works in the cluster without pub/sub and without a database connection that stays open.
- The text is the same as in the web app (`web/src/notify/api.ts`), in the user's language (nl or
  en). A click on the notification opens its link in the web app.
- Off = no routes (404), nothing imported, no JS (the block in Account is an own chunk). The
  topics are kept.

## When the app accepts no path in the server address

No longer needed since 8/12: the server is the platform's own address, without path. An old
setting with `/ntfy` or a proxy host to `/ntfy/` keeps working.

## With the ClusterForge relay cluster (postfix-relay 1.1.0 with ntfy)

/beheer → Plugins → Notifications on your phone → Settings:

- **Own ntfy server**: `http://<VIP of the relay cluster>`.
- **Token for sending**: a token of that ntfy server that may send.
- **Address for the app**: e.g. `https://ntfy.<domain>` (proxy host in NPM), otherwise the
  server.
- **Address of the platform**: for the link in the notification.

Then every notification also goes to that server, on the topic of every user who turned it on in
Account (hook `notification_added` in `app/notify.py`, in the background, once per notification:
the node that creates the notification sends it). Account then shows that address; in the app you
log in with a user of that ntfy server (it asks a login to read). The built-in address `/ntfy`
keeps working too.

## Central ntfy of ClusterForge (8/12)

The central ntfy server gives every app a token that may only write to its own topic (`media`).
The secret per-user topics above do not fit that: for the central server use the plugin
**Notifications to ntfy (admin)** (`docs/ntfy-media.md`). The built-in per-user address `/ntfy`
keeps working.
