# Conversations (plugin `gesprekken`)

As of 7-12-2026. Request from Jonas: "a chat/video app like Nextcloud Talk, WhatsApp, Messenger +
integration Android app". Own code, no Nextcloud Talk, Matrix or coturn.

## What it can do

- **Conversations** with one person (1-on-1, only one per pair) or a **group** (name, admin who
  adds or removes people, leave yourself; there is always an admin).
- **Messages**: text (Enter sends, Shift+Enter a new line), edit or remove your own message ("This
  message was deleted"), "… is typing…", load older messages.
- **Read status** like WhatsApp: ✓ sent, ✓✓ delivered (a device received it), blue ✓✓ read (in a
  group: by everyone; the tooltip says by whom). The unread count is in the list.
- **Sharing files**: a file or folder from Files, or from the device (that goes into the folder
  *Gesprekken* in your Files). Every other member gets an ordinary share to view, like Nextcloud
  Talk: it is also under Shared with me and opens in the normal viewer. A photo or video shows a
  thumbnail. Revoke sharing = under Share in Files.
- **Calling** with audio or video, 1-on-1 and in a group (everyone with everyone, fine up to a
  handful of people), microphone and camera off/on, screen sharing. The call screen lives in the
  shell: a call comes in on every page (with ringtone) and continues when you click on. Nobody
  answers within 45 s: *missed call*. The conversation gets a line with the duration.
- **Notifications**: a new message gives a notification (bell, and via the plugins ntfy and mail
  a push notification) for whoever is not connected live anywhere; a call always (priority 5 in
  ntfy: the phone rings), a missed call too. *Mute notifications* per conversation.
- **Android app** (0.3.0): tab *Gesprekken*, see below.

Guests (role guest) cannot chat.

## How it works

- API: `api/app/routers/gesprekken.py` (list of routes at the top), calls and cleanup task:
  `api/app/gesprekken.py`. Tables `chat_room`, `chat_member` (read up to, delivered up to, muted,
  role), `chat_message` (increasing number) — migration 0050.
- **Live** via the existing stream `/api/v1/events` (Server-Sent Events): `chat.message`,
  `chat.changed`, `chat.read`, `chat.typing`, `chat.room`, and for calls `call.ring`,
  `call.joined`, `call.left`, `call.declined`, `call.signal`, `call.ended`. No WebSocket needed:
  serve.py only allows the office tunnel as WebSocket, and the WebRTC signals (offer, answer, ICE
  candidates) are a handful of small messages per call: the browser sends them with
  `POST …/oproep/signaal`, the platform puts them on the stream of that one recipient.
- **Calls** live in the process memory (like the stream itself): the platform runs as one active
  process (single, or on the VIP node of the cluster). A participant without heartbeat (10 s)
  drops out of the call after 35 s.
- **WebRTC**: `web/src/gesprekken/callStore.ts`. Whoever answers or joins later sends an offer to
  every participant already there; whoever was already there only answers (no "glare").
- Camera and microphone: the header `Permissions-Policy` allows `camera=(self),
  microphone=(self), display-capture=(self)` as long as the plugin is on (otherwise everything
  closed, as before). Calling needs https (or localhost): otherwise the browser gives no
  microphone.
- Off: no routes, no task, no tab, no call screen (own chunks); the messages stay.

## Calling outside your own network (TURN)

At home (same LAN) the devices find each other directly. From outside (4G, somewhere else) a
**TURN server** is needed that relays video and audio. It is our own: `infra/turn/turn.py` (only
the Python standard library; STUN, TURN over UDP and TCP, temporary credentials according to the
"TURN REST API"). Tested with Chromium in `e2e/test_turn_relay.py`.

1. On a machine in the LAN (e.g. the VIP node or an own LXC): `infra/turn`, fill in `.env`
   (`TURN_SECRET`, `TURN_RELAY_IP` = LAN IP, `TURN_EXTERNAL_IP` = public IP), `docker compose up
   -d`.
2. Router: forward **3478 UDP + TCP** and **49160–49200 UDP** to that machine. (Nginx Proxy
   Manager cannot do this: it is not http.)
3. Admin → Plugins → Conversations → Settings: *TURN server(s)*
   `turn:<public address>:3478?transport=udp,turn:<public address>:3478?transport=tcp`, *Secret*
   = `TURN_SECRET`, optionally *STUN server(s)* `stun:<public address>:3478`.

In the cluster (ClusterForge): an own stack `turn` on one node with `network_mode: host`, publish
ports 3478/udp+tcp and 49160-49200/udp, `TURN_RELAY_IP` = IP of that node.

## Android app

Tab *Gesprekken* (`apps/android/.../ui/Chat.kt`): the page `/gesprekken` in a WebView, so calling
works exactly as in the browser. The access token comes from the app via `addWebMessageListener`
with only the platform's origin (not `addJavascriptInterface`, which an embedded frame would see
too); the web app uses that bridge in `api.ts` (`appBridge`) instead of the refresh cookie. The
WebView stays alive on another tab (a call continues); an incoming call makes the app jump to
Gesprekken. With the app closed the notification comes via the ntfy app (plugin ntfy).

## Not built (yet)

End-to-end encryption (the messages are on the platform like files), voice messages, emoji
reactions, forwarding messages, an SFU for large group calls.
