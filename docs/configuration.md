# Configuration

Most settings are in the web interface under **Admin**. Server settings are in
`/opt/platform/.env` (full install) or `.env` next to `compose.yaml` (quick start); after a
change run the install script again, or `docker compose up -d`.

## HTTPS

**Directly from the internet**: point your domain (A record) to your public IP and forward ports
**80 and 443** to the server. Enter the domain under *Admin → Security → HTTPS*. The platform
requests a Let's Encrypt certificate itself and renews it in time. *Test mode* uses the Let's
Encrypt staging environment first.

**Behind a reverse proxy** (e.g. Nginx Proxy Manager): leave HTTPS empty in Admin and set

```ini
TRUSTED_PROXIES=192.0.2.10       # address(es) or subnet of the proxy, comma separated
```

Create a proxy host to `http://<server>:<PORT>` with **WebSockets** on (the office editor uses
them). Only from these addresses does the platform trust `X-Forwarded-For`/`-Proto`.

## First admin (setup code)

As long as there is no account, creating the first admin needs a one-time **setup code**. The
installer prints it at the end; it is also in the app log (`docker compose logs platform`) and
`python -m app.cli setup-code` in the app container shows it again. It is used up once the admin
exists. `PLATFORM_SETUP_CODE=<code>` sets your own code. Signing in locally (password + 2FA)
always keeps working; SSO is only an addition and never creates the first admin.

## Language

Everyone picks their own language in the account menu (top right). The **default language of the
installation** (for people who did not choose yet, and on the sign-in page) is set under
*Admin → Overview → Branding → Default language*, or with `PLATFORM_DEFAULT_LOCALE=en|nl`
(`DEFAULT_LOCALE` in the quick start `.env`). Without either, the browser's language is used,
otherwise English.

## Time zone

The server works out "today", day boundaries, due dates of tasks, recurring budget transactions
and calendar times without a zone in one time zone: `PLATFORM_TIMEZONE` (`TIMEZONE` in the quick
start `.env`), an IANA name such as `Europe/London` or `America/New_York`. Without it,
`Europe/Amsterdam` is used. An unknown name stops the app at start with a clear message.

## Plugins

*Admin → Plugins* lists every plugin with its settings. On a new installation the
stable plugins are on and the experimental ones off (see [Installation](install.md#what-is-on-after-a-new-install));
plugins with a download (e.g. the editors) are installed with one click. Turning a plugin off
never deletes data. Playing ROMs from a Games library: see [Emulators](emulators.md).

### DLNA media server

The *DLNA media server* plugin (off by default) lets TVs, receivers, amplifiers and apps such as
VLC, Kodi and BubbleUPnP play your movies, series and music without an app of our own. They see
the libraries of one account (setting *Account*; empty = the first administrator), from a private
network only. There is no login (DLNA has none) and no transcoding: the TV gets the file as it
is. An external `.srt` is passed along as subtitles.

TVs find the server through multicast (SSDP, UDP 1900), which does not cross Docker's bridge
network: run the container on the host network (`network_mode: host`, or macvlan). The HTTP port
is 8200 by default. If the server announces the wrong IP, fill in *Address*. In a cluster, pick
one node with *Only on node*, or every node shows up as its own server.

Sonos does not play from DLNA servers; use its music library over SMB (plugin *SMB*) instead.

## Alerts on server problems

Off by default; set `ALERT_WATCH=true` in `.env`. The app then checks the status of *Admin*
every minute (database, storage folder, background jobs, certificate). When a problem stays for 3
minutes, the admins get one notification (bell, push via ntfy, mail via the plugin Mail), and one
more when it is resolved. With the database down, the alert goes straight to the central ntfy
(`NTFY_URL`) and to `ALERT_MAIL`. If the whole server goes down it cannot report anything
itself: create a 5-minute check at [healthchecks.io](https://healthchecks.io) or in Uptime Kuma
(monitor "Push") and put its URL in `ALERT_HEARTBEAT_URL`. In a cluster ClusterForge does this;
the watch does nothing there.

## Branding

*Admin → Overview → Branding*: your own logo, sign-in background and accent colour.

## Important `.env` keys

| Key | Default | Meaning |
|---|---|---|
| `DATA_ROOT` | `/tank/platform` or `/opt/platform/data/platform` | where all data lives |
| `PORT` / `HTTPS_PORT` | `80` / `443` | ports on the host |
| `TRUSTED_PROXIES` | empty | reverse proxy addresses |
| `SECURE_COOKIES` | `false` | `true` when served over https |
| `PASSKEY_RP_ID` | empty | the domain passkeys belong to (e.g. `media.example.com`); empty = the request's host name |
| `TIMEZONE` | `Europe/Amsterdam` | time zone of the calendar, notifications and photos without one (e.g. `Europe/London`); the one-line install fills in the zone of the machine |
| `MAX_UPLOAD_BYTES` | 50 GiB | largest upload |
| `HEALTH_TOKEN` | empty | token for `/health/details` and `/metrics` (monitoring) |
| `ALERT_WATCH` | `false` | alerts on server problems (see above) |
| `ALERT_MAIL` / `ALERT_SMTP` | empty | email on a system problem to these addresses, via this relay (`host:port`; empty = relay of the plugin Mail) |
| `ALERT_HEARTBEAT_URL` | empty | a ping every minute (healthchecks.io, Uptime Kuma) that alerts you when everything is down |
| `OFFICE`, `ANALYSE`, `BEELD`, `PLAATSEN`, `ZELFUPDATE` | `aan` | optional parts (`aan`/`uit`) |
