# Admin guide

What you do as admin on the platform, in plain language. Everything is on **/beheer** (admins
only). For family members there is [aan-de-slag.md](aan-de-slag.md); installing and updating are
in [infra/single/README.md](../infra/single/README.md) (one container) and
[runbooks/cluster.md](runbooks/cluster.md) (the cluster).

## Accounts

- **New user** (on /beheer → Users): name, e-mail address, a first password (at least the number
  of characters shown), the role (user or admin) and optionally a **quota** in GB (empty = the
  server default, 0 = unlimited). Pass the first password on in person; the user then chooses
  their own password. Also send them [aan-de-slag.md](aan-de-slag.md).
- **Block**: the user can no longer log in and is logged out everywhere; their files and shares
  stay. **Unblock** undoes that.
- **Delete…** removes the account and all its files for good, in the background. Only possible for
  a blocked account and cannot be undone.
- **Turn off 2FA**: for someone who lost their phone but still knows their password.
- **Groups** (/beheer → Groups): people together, so you share a folder with "Family" in one go.

## Branding: own logo and background

In **Overview → Branding** you choose an own logo (top bar and login screen) and a background for
every page, like in Nextcloud. The background always fills the whole screen (the longest side is
cropped); the pages sit on it on a semi-transparent panel in the theme's colour. Below that you
choose an **accent colour** (buttons, links, selection); the text on buttons becomes white or
black by itself. PNG, JPEG or WebP; the logo at most 1 MB, the background at most 5 MB. No SVG: it
can contain script. **Restore default** removes them again. They are in the database, so in the
cluster all nodes see the same (API: `api/app/routers/branding.py`).

## Someone can no longer log in

1. The user clicks **Forgot password or can't log in?** on the login page and gets a code such as
   `RESET-7KQ2-M9XD-4TNB-H3VA` (valid for 24 hours).
2. You paste that code in the container's console (Proxmox console, not via ClusterForge):

   ```bash
   docker exec -it $(docker ps -qf label=com.docker.compose.service=platform) python -m app.cli reset-account RESET-7KQ2-M9XD-4TNB-H3VA
   ```

3. You see which account it is for and a **temporary password** (valid for one hour). Pass it on;
   when logging in the user chooses a new password right away and turns 2FA on again.

The full explanation (also for the cluster) is in
[infra/single/README.md](../infra/single/README.md#kan-niet-inloggen-wachtwoord-of-2fa-kwijt).

## Storage

- **/beheer → Storage** shows how much space everything takes (after deduplication), per user,
  with earlier versions and the trash bins separately.
- **Trash retention**: after how many days the platform deletes thrown-away files for good by
  itself (0 = only when the user empties their trash). It cleans up every hour.
- When the disk is more than 80 % full, admins get a notification at the bell (one per day). Then
  clean up or give the container more space.
- Users see a warning themselves at the top of Files from 90 % of their quota.

## Security

On **/beheer → Security**:

- **2FA mandatory for everyone**: whoever has no 2FA yet must turn it on first after logging in.
- **HTTPS** with an own domain and Let's Encrypt, when the platform is not behind Nginx Proxy
  Manager. The HSTS header is normally sent by the reverse proxy (NPM/ClusterForge), not the app.
  Without proxy: set `HSTS=true` in `/opt/platform/.env` (`PLATFORM_HSTS`), then the app sends it
  itself over https with this certificate.
- **Public links**: all links with which users share something with people without an account,
  with owner, password and expiry date. **Revoke** works right away. You do not see the address
  itself.
- **Security log**: logins (succeeded, failed, locked), passwords and 2FA, accounts and links,
  kept 180 days. Many "failed" for one account means someone tries to guess a password; the
  account is then locked for a while automatically.
- **Calendar subscriptions**: all iCal addresses users follow as a calendar, with owner, the
  number of items and the last fetch or the error; the errors are at the top. **Remove** removes
  the subscription from the user; **Retry** (on an error) fetches it right away, with the owner's
  permissions. A plugin source is shown in plain language ("Afvalkalender (recycleapp.be)" instead
  of `afval:recycleapp?…`). A subscription that never fetched anything and has an error is a
  **failed attempt** (before 8-12 a waste calendar that failed when adding could stay half
  behind): at the top there is then **Clean up failed attempts**, which removes only those (never
  by itself). The server fetches each address every hour, itself (not the user's browser).
  Therefore:
  - only `http(s)://` and `webcal://`, no address with a password in it, at most 10 MB and 20
    seconds, and every redirect is checked again;
  - an address in the **own network** (192.168.…, 10.…) can only be chosen by an admin, so a user
    cannot probe services in the LAN via the server; loopback (127.0.0.1) and link-local
    (169.254.…) never;
  - at most 20 subscriptions per user;
  - frugal: the server asks with the ETag and Last-Modified of the previous time; if the source
    says "nothing changed" (304) or the content is the same, everything stays as it was
    (migration 0037).

## Tasks and notifications

- **/beheer → Tasks**: what the platform does in the background (creating previews, indexing,
  media). Failed tasks can be restarted in one go.
- Whoever started an upscale or subtitles gets a notification when it is done or failed.
- **NAS sync** (/beheer → Storage): ordinary files two-way with a folder on the NAS, to be turned
  on per user; deleted goes to the trash or to `.verwijderd/` on the other side for 30 days. Per
  library you choose normal storage or a **NAS folder** (one copy, on the NAS). Only with
  `NAS_DIR` in .env. Runbook: `docs/runbooks/nas-sync.md` (migrations 0039 and 0040).
- **AI upscale** (Files, right-click a photo or video): ordinary users can also put an own photo
  (×2 or ×4) or video (AI 4K) in the upscaler's queue, at most 20 at once per user. Style
  *natural* (photos, film) or *animation* (drawings, cartoons). The upscaler only works from :20
  to :35 (configurable at /beheer → Media) (migration 0038).
- Reminders for appointments: a quarter of an hour before the start (or at the time of the
  reminder in the calendar app) a notification, for the owner and whoever got the calendar
  shared. A cluster sends only one too.

## Collaborating

- **Activity** (/activiteit): who added, changed, moved, deleted or shared what, in your own files
  and in what is shared with you. The lines stay **90 days** and then go away by themselves
  (cleaned up every hour). A bulk action on many files gives at most 200 lines; the last says how
  many more belonged to it.
- **Comments** on folders and files: whoever may see it may join in; the writer or the owner
  removes a comment. At most 30 per minute per user (every comment gives notifications). Comments
  go away with the file; from a deleted account the text stays without name.
- **Shared calendars and address books**: a user shares them themselves under Calendar →
  Connect, to read or edit, with someone or a group. Whoever got a calendar can **leave** it
  themselves, except when it came via a group: then remove the user from the group or ask the
  owner. More in [agenda-contacten.md](agenda-contacten.md).

## Backup

- Everything is in the data folder (`/tank/platform`, or `/opt/platform/data/platform` without
  `/tank`). A **ZFS snapshot** of it on the Proxmox host is a valid backup.
- Before every update the install script makes a copy of the database in the folder `backup`
  next to it. That is a safety net for the update, not a backup: it is on the same disk.
- Calendars, contacts, tasks, comments and the activity are in the database, so in the snapshot
  too. A subscription is simply fetched again after a restore. A user can also export their
  calendar and contacts themselves at /agenda → Connect.
- In the cluster: see [runbooks/cluster.md](runbooks/cluster.md).

## When something goes wrong

The runbooks per component are in
[README.md](README.md#runbooks-when-something-goes-wrong): media, office, search, faces, the
cluster and replication.
