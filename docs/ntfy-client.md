# Push notifications in the web app (plugin `ntfy-client`)

State: 7-12-2026 (updated 8-12), on Jonas' request. An ntfy client in the platform, like the ntfy
app on the phone: receive, read and manage messages from an ntfy server. Separate from plugin
`ntfy` (which sends the platform's notifications to your phone). No container, no extra
dependency.

## Use

1. /beheer → Plugins: turn on "ntfy-client" (on by default).
2. Mail & notifications → **Push notifications** → Add server: name, address (e.g.
   `http://<ntfy-server>:<port>`), optionally user+password or token. The platform tests the
   server at once (`/v1/health`).
3. Follow a topic (e.g. `monitoring`, `systemen`, `media`, `clusterforge`). The old messages
   arrive at once, new ones within 60 s.
4. Per message: read, delete. Per topic: mark all read, clear, mute, unfollow, **minimum
   priority**, send a message yourself. Several servers can sit side by side.
5. If you turned on "Notifications on your phone" in Account, the platform's built-in server
   ("Media", built in) is there by itself, with your own topic: read only.

## Priority

Every topic has a minimum priority (1 = everything, 5 = urgent only). A message below it is kept
and shown (a bit lighter), but does not count as unread. Zabbix → ntfy as in Jonas' monitoring:
Disaster 5, High 4, Average 3, Warning 2, Information 1.

## How

- Servers and topics per user in setting `ntfy_client`; password/token encrypted
  (`secrets.seal`). Messages in table `ntfy_message` (migration 0045), unique per user + topic +
  ntfy id, so several nodes fetching at once gives no duplicates. Max 1000 per topic.
- Background job `app.ntfy_client:loop` does `GET <server>/<topic>/json?poll=1&since=<last id>`
  every 60 s; a muted topic, or a message below the minimum priority, is stored as read. New
  messages → event `ntfy-client`, the page reloads.
- The built-in server (`builtin` in the setting) fetches nothing over the network: it reads the
  bell's notifications like the ntfy stream (`app.routers.ntfy:poll_local`). You cannot edit it or
  send anything to it (409 `ntfy_builtin`).
- API: `/api/v1/ntfy-client` (servers, subs, messages, read, refresh, send). Guests: 403.
- Links in messages: http(s) only.
- Off = no routes, no job, no JS; table and settings are kept.
