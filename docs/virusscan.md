# Virus scan (plugin `virusscan`)

Checks new files in the background with ClamAV. **Off** by default.

## How it works

- A loop (`app/virusscan.py`, only when the plugin is on, one node at a time through
  `app.singleton`) takes the next blobs in order of `created_at` every 30 s and sends the content
  to clamd with the INSTREAM protocol. Nothing is in the upload path.
- The same content (blob) is scanned only once. The cursor and counts are in the setting
  `virusscan`; no migration.
- Found: every file with that content goes to the owner's trash (option "Infected to the trash",
  on by default) and the owner and all admins get a notification (kind `virus`). Restoring is
  possible from the trash.
- clamd unreachable: the cursor stays where it is, nothing is skipped. If clamd refuses one file
  (e.g. too large for its StreamMaxLength), that is counted and skipped.
- Larger than "Largest file (MB)" (default 100): not scanned, counted as `too_big`.
- First time on: only new files, unless "Existing files too" is on.
- Status for admins: `GET /api/v1/admin/virusscan`.

## ClamAV

- Single node: `VIRUSSCAN=aan` in `/opt/platform/.env`, then the update command. install.sh
  includes `infra/single/compose.virusscan.yaml` (image `clamav/clamav-debian:1.4`, amd64 and
  arm64, 1.5 GB memory limit, definitions in volume `clamav-db`, port 3310 internal only). Then
  turn the plugin on in Admin → Plugins.
- Cluster (ClusterForge): clamav-daemon 1.4 per node via apt, with `MemoryMax=1536M` in the
  systemd unit, listening on a TCP port the app can reach; then set the option "ClamAV address"
  to that address (e.g. `127.0.0.1` or the node IP). The thread "Clustertemplate stabiel maken"
  takes care of that.
- clamd uses ±1 GB of memory for the definitions.
