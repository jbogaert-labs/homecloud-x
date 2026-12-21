# Damaged files in media (self-repair)

Bugfix round 1 of 8/12. Cause: after the storage outage of 2-3/12, 32 files were missing pieces
(chunks) on all three copies in SeaweedFS. Reading gave `EIO`; the analysis retried them on every
scan (some 700 failed tasks) and nobody got a notification.

## What the app does now

1. **Detect.** A read error `EIO` in the media worker (also in ffmpeg/ffprobe lines:
   "Input/output error") is the error code `damaged`. The probe of that content then stays on
   *failed / damaged* for good: the scanner queues no new analysis. Another read error (the mount
   is briefly gone, `ENOTCONN`) is not damage: that task retries later.
2. **Read back after an import.** One hour after every import of a video or music file (also what
   Movie/series download fetches) the task `media.controle` reads the whole file again and checks
   the sha256 (a blob is named after its content). After an hour it is no longer in the mount's
   cache, so it really comes from storage.
3. **Check** (Admin → Media → Libraries → Check) reads a whole library this way. For a large
   library that takes hours; an import always goes first (same queue, lower rank). What is
   readable again loses its mark.
4. **Notify.** Every 5 minutes one round (in the cluster on one node) bundles what is new into one
   notification for the admins: the bell (with the names) and the central ntfy (plugin
   `ntfy-media`, problem ID `media-beschadigd`, priority 4, without names). When nothing is
   damaged any more, "resolved".
5. **Repair.** First read again: if that works, only the mark goes (the analysis starts again).
   Otherwise, for a movie or episode with a TMDB id in a movies or series library: Movie/series
   download follows the title (with that season), whatever brought the file no longer counts (the
   grab goes to *failed* with the reason "Bestand beschadigd in de opslag; opnieuw gezocht",
   which does **not** blacklist the release), the old file goes to the owner's trash and the next
   round of media management (within a minute) searches a new copy. Without TMDB id, music, or
   with Movie/series download off: "by hand", with the reason in the list.
6. **Automatic** (on by default): after 10 minutes (a hiccup resolves itself this way). Not when
   more than 50 are damaged at once or 100 were already repaired today: that many at once points
   to the storage itself (a volume gone). Then automatic repair is paused, the notification says
   so, and **Repair all** does it by hand (that lifts the pause).

## Where

- Admin → Media → **Damaged files**: the list, Repair per file, Repair all, the checkbox Repair
  automatically and what was repaired last.
- API: `GET /api/v1/admin/media/damaged`, `POST /api/v1/admin/media/damaged/repair`
  (`{"shas": [...]}` or `{}` for all), `PUT /api/v1/admin/media/damaged/auto`,
  `POST /api/v1/admin/media/libraries/{id}/check`.
- Code: `api/app/media/integrity.py` (the header explains the whole flow),
  `web/src/admin/DamagedBlock.tsx`.

## What ClusterForge does

The storage itself (weekly `volume.fsck`, alarm on missing chunks) belongs to ClusterForge. If a
volume is missing, look there first; the pause of automatic repair exists exactly for that.
