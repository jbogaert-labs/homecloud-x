# Notification centre (plugin `meldingen`)

The central notification system (plan of 8/12/2026, approved by the maintainer): one place in media to see
whether there are fires anywhere. Code: `api/app/meldingen.py`, `api/app/routers/meldingen.py`,
`web/src/meldingen/`, Android `apps/android` (tab Meldingen). Tables `melding_*` (migration 0059).

## Agreements for all applications

Transport: ntfy on the mail relay cluster (VIP `192.168.0.109`), **one channel (topic) per
application** (`media`, `clusterforge`, `vaultx`, ...).

1. **Division of roles, nothing twice.** ClusterForge reports all infra (service up/down, disk,
   backups, certificates, updates, DB replicas) on the channel of the app concerned (media down →
   channel `media`). An app only reports its own functional matters (failed import, scan result,
   vault sync fails, ...).
2. **Problems, not a message stream.** Every notification has a fixed problem ID: the ntfy
   `sequence_id` (ntfy 2.16+, header `X-Sequence-ID` or field `sequence_id` in JSON). A
   "Resolved" message with the same ID closes the problem: tag `opgelost` (or `resolved`), or a
   title starting with `Opgelost:`; an ntfy *delete* of that ID closes it too. Repeats with the
   same ID add up (one line, `3×`). Without sequence_id: a tag `id:<problem-id>`, otherwise the
   title (without `Opgelost:`).
3. **Fixed priorities:**

   | Prio | Meaning | Example | Phone |
   |---|---|---|---|
   | 5 | service down / data loss | media down | sound, also at night |
   | 4 | degraded / backup failed | backup failed, camera unreachable | sound |
   | 3 | warning | Insights threshold | silent |
   | 2 | info | platform updated | silent |
   | 1 | succeeded / noise | backup succeeded, resolved | no notification |

   Priority 1-2 is not a problem: closed right away (but in the list). Priority 1 never counts as
   unread.
4. **Safety net:** when media is down, ClusterForge also sends "media down" by mail (relay);
   ClusterForge also watches ntfy itself.

Example (an app):

```sh
curl -H "Authorization: Bearer $NTFY_TOKEN" -H "X-Sequence-ID: import-nas" -H "Priority: 4" \
     -H "Title: Import failed" -d "The NAS import has been failing since 03:00" http://192.168.0.109/vaultx
# resolved:
curl -H "Authorization: Bearer $NTFY_TOKEN" -H "X-Sequence-ID: import-nas" -H "Priority: 1" \
     -H "Tags: opgelost" -H "Title: Opgelost: Import failed" -d "Import runs again" \
     http://192.168.0.109/vaultx
```

## In media

- **Plugin `meldingen`** (Admin → Plugins → Notification centre): ntfy server (empty: `NTFY_URL`,
  otherwise the VIP), a token that may **read** the channels (`NTFY_READ_TOKEN`), the channels as
  `topic=Name, ...` (`NTFY_KANALEN`, default `media=Media, clusterforge=ClusterForge`), and
  whether ordinary users see it too (by default only the admin).
- **Page `/meldingen`** (Communication → Notifications, the one place for all notifications of
  the cluster; tab next to Mail and Push notifications; Ctrl+K "notification centre"): at the top
  the status board (per app green = nothing open, yellow = warning, orange = degraded, red = down,
  grey = no data/ntfy unreachable), clicking a tile = filter on that channel. Below it the
  problems: filter on channel, the 5 levels, open/resolved and unread; sort by time or severity;
  per problem (un)read and the history; "Mark all as read" (per channel when one is chosen). Read
  is per user.
- **Fetching:** every minute `GET /<topic>/json?poll=1&since=<last id>` per channel (every node
  may; unique keys keep duplicates out), and right away with Refresh. Live to open pages via the
  event `meldingen`.
- **Media's own notifications** go via plugin `ntfy-media` (write token, topic `media`) with
  problem ID `media-<key>` and "resolved" according to the agreements above.
- **Standalone:** without ntfy media works fine; the status board then shows "no data".

API: see the header of `api/app/routers/meldingen.py`.

## Android app (0.5.0)

The bell at the top right in Media opens the Notification centre (status board + problems; tap =
read). Every 15 minutes (WorkManager; Android does not allow more often) the app fetches new
problems (`/problemen?after=`) and reports them in three channels: *down or data loss (5)* with
sound and high priority, *degraded (4)* with sound, *warning and info (3, 2)* silent; 1 no
notification. A resolved problem removes its notification. Whoever wants it right away follows
the same channels in the ntfy app too (which replaces a notification with the same sequence_id).

Since 0.8.3: at the bottom of the Notification centre, per channel *Notify on this phone* on or
off (a resolved problem also removes its notification when you do not follow the channel).
Priority 5 has its own Android channel (`meldingen_plat`) with the alarm sound on the alarm
stream: it sounds even when the phone is on silent. Breaking through *Do not disturb* is turned
on with *Settings for priority 5* (Android does not let an app turn that on itself without Do not
disturb access).

## Watching the receiver (test round 13/12)

After 8/12 nothing arrived in the Notification centre any more, while ClusterForge did report.
Now:

- **Automatic restart**: a fetch round that takes longer than 120 s (e.g. a database connection
  to a primary that is gone after a failover) is aborted; the next round starts fresh. One message
  that cannot be stored (e.g. a NUL character, which PostgreSQL refuses) is logged and skipped
  instead of holding up the whole channel.
- **Last notification received at**: every tile of the status board shows when the last message
  of that channel arrived, and a fetch error (token, server, unreachable, or the receiver has
  stopped) even when there are open problems.
- **Silent for long**: option `stil_uren` (default 24, 0 = off). When nothing arrives on a channel
  for that long, the tile says so and the admins get one notification (`meldingen_stil`) in the
  bell, until something arrives again.
