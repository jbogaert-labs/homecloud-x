# Disk management (plugin `schijfbeheer`)

Admin → **Disk management** (NL: *Schijfbeheer*) is where the platform manages the disks of the
Proxmox hosts it runs on. The long-term goal is to replace a separate NAS system such as TrueNAS:
disks and SMART health, ZFS pools that can grow, log and cache devices, snapshots and scrubs,
alerts, and libraries linked to storage. The plugin is off by default.

## Design

The platform runs in an **unprivileged LXC container**. It cannot see physical disks, read SMART
data or run `zpool`. Everything that touches a disk therefore happens on the Proxmox host, through
two paths:

| Path | Used for |
| --- | --- |
| **Proxmox VE API** (API token with its own role) | listing disks and SMART, creating a ZFS pool, adding it as Proxmox storage, pool status, adding or growing a container mount point |
| **ClusterForge agent** (already runs as root on every node) | what the API cannot do: extending a pool, replacing a disk, SLOG/L2ARC/special vdevs, starting scrubs, datasets and their properties, snapshot schedules, the ARC limit |
| **The platform** (in the container) | the pages, plans and confirmations, monitoring and alerts, and using the storage (plain or blob) for libraries |

No raw disk passthrough into the container, and no second root agent: the ClusterForge agent gets
a fixed list of ZFS actions (no free shell), each with a dry run.

## Phases

| Phase | What | Writes? |
| --- | --- | --- |
| A1 | Plugin, Admin → Disk management, Proxmox connection; overview of nodes, disks, ZFS pools, storages and container mount points | no |
| A2 | SMART details, pool status and last scrub, hourly check with alerts | no |
| B3 | Add or grow a mount point on a container | yes, Proxmox API |
| B4 | Create a ZFS pool from empty disks | yes, Proxmox API |
| C5–C8 | Scrubs and snapshots, extending pools and replacing disks, log/cache/ARC, datasets | yes, ClusterForge agent |
| D9 | Plain or blob storage per library: a read-only NAS map reads a ZFS dataset in place (blob stays the default) | migration 0072 |
| D10 | Moving data off an existing TrueNAS pool: import the pool, bind a dataset read-only into the container, use the import | yes, ClusterForge agent |

Every write is off until an admin turns it on, shows a dry run with the exact command first, and
asks for confirmation (for disks: type the serial number). Only empty disks can be chosen for a
new pool.

## Phase A: connecting (read only)

Create a role that can only look, a user and a token, in the shell of one Proxmox node:

```sh
pveum role add MediaDiskAudit -privs "Sys.Audit VM.Audit Datastore.Audit"
pveum user add media@pve
pveum acl modify / -user media@pve -role MediaDiskAudit
pveum user token add media@pve schijfbeheer --privsep 0
```

Then, in Admin → Plugins → Disk management, turn the plugin on and fill in:

- **Proxmox address**: `https://<node>:8006` (in a Proxmox cluster one node sees all nodes);
- **Token ID**: `media@pve!schijfbeheer`;
- **Token secret**: the value Proxmox showed once when creating the token;
- **Certificate fingerprint**: the SHA-256 fingerprint of `pve-ssl.pem` (node → System →
  Certificates). With a fingerprint the platform first fetches the certificate without sending
  anything, compares it, and only then connects with a TLS context that trusts exactly that
  certificate: the token never reaches a server with a different certificate. Empty means the
  certificate must be valid for the system CAs (for example from ACME). When the check fails, the
  page shows the fingerprint the server presented, to compare with Proxmox.

## Hourly check (phase A2)

Every hour one node of the platform reads the overview and the status of every ZFS pool and
looks for problems. A new problem notifies every admin once (kind `disk_health`, in the bell, by
ntfy and mail when those plugins are on); a solved problem notifies again. The open problems are
kept in the setting `schijfbeheer_monitor`, so a restart does not repeat them. When Proxmox cannot
be read, the problems stay as they were and the page shows the error.

| Problem | When | ntfy priority |
| --- | --- | --- |
| `disk_failed` | SMART health is not PASSED/OK (UNKNOWN is ignored) | 5 |
| `pool_state` | a pool is not ONLINE | 5 |
| `disk_worn` | an SSD has less than 10 % of its life left | 4 |
| `pool_full` | a pool is 80 % full or more | 4 |
| `node_offline` | a Proxmox node is offline | 4 |
| `scrub_old` | the last scrub ended more than 35 days ago (not while one runs) | 3 |

## Phase B: changes through the Proxmox API

Phase B adds three changes. All of them are **off** until an admin turns on the plugin option
**Allow changes** (Admin → Plugins → Disk management), and the token then also needs a role that
may write. In the shell of a Proxmox node:

```sh
pveum role add MediaDiskWrite -privs "VM.Config.Disk Datastore.AllocateSpace Datastore.Allocate Sys.Modify"
pveum acl modify / -user media@pve -role MediaDiskWrite
```

| Change | Button | Proxmox call | Same as on the host |
| --- | --- | --- | --- |
| Add a disk to a container | *Add disk* next to the CT | `PUT /nodes/{node}/lxc/{id}/config` (`mpN`) | `pct set <id> -mpN <storage>:<GiB>,mp=<path>,backup=<0\|1>` |
| Grow a mount point or the root disk | *Grow* next to the mount point | `PUT /nodes/{node}/lxc/{id}/resize` | `pct resize <id> <mpN\|rootfs> +<n>G` |
| Create a ZFS pool from empty disks | *Create pool* next to the ZFS pools | `POST /nodes/{node}/disks/zfs` | `pvesh create /nodes/<node>/disks/zfs --name … --raidlevel … --devices …` |

Every change goes in two steps:

1. **Dry run.** The server reads a fresh overview and checks the request: the node is online, the
   CT is on that node, the path is absolute and not a system path (`/`, `/etc`, `/usr`, …) and not
   in use, the storage is active and may hold container disks (`rootdir`), there is enough free
   space, a bind mount is never grown, and a new pool uses only disks Proxmox reports as unused,
   with enough disks for the layout (single 1, mirror 2, raid10 4 and even, raidz 3, raidz2 4,
   raidz3 5). Nothing changes. The page shows the exact command, the warnings (data on the disks
   is lost, growing cannot be undone, a single disk has no protection, disks of different sizes,
   a disk with bad SMART health, a running CT may need a restart, the owner of the new folder in
   an unprivileged CT) and a signed plan, valid for 10 minutes.
2. **Run.** The admin types the confirmation (the CT number; for a new pool the **serial number of
   every disk**) and their own password. The server checks the signature and the confirmation,
   plans again on a fresh overview (a disk that got used in the meantime stops it), then makes the
   one API call and waits up to two minutes for the Proxmox task. A failed task returns its exit
   status. Every run, also a failed one, is written to the security log (kind `disk_change`, with
   the command).

The platform never chooses a disk, a size or a layout by itself, and there is no delete: removing
a mount point or destroying a pool stays a manual step on the host.

After adding a mount point to an unprivileged CT, the new folder belongs to root as seen from the
host. Give it to the app user inside the CT (`chown 10001:10001 <path>`) before using it.

## Phase C: ZFS through ClusterForge

The Proxmox API cannot start a scrub, make a snapshot, add a vdev, or set the ARC. For those
actions the platform asks ClusterForge, whose agent already runs as root on every Proxmox node.
ClusterForge runs them from a fixed list (ClusterForge `docs/zfs-actions.md`), and there is no
free shell.

Setup:

1. In ClusterForge, turn on the plugin **ZFS**. Then create an API token under Settings → API
   tokens with the purpose **ZFS actions** (scope `zfs`).
2. In Admin → Plugins → Disk management, fill in **ClusterForge address** (for example
   `http://192.168.1.20:8080`) and **ClusterForge API token**. Fill in the fingerprint only
   for https with ClusterForge's own certificate.
3. Leave **Allow changes** on, as in phase B.

Each node then gets **Show ZFS**, which reads the state through ClusterForge on demand:

| Part | What you can do |
| --- | --- |
| Pools | start or stop a scrub; **Expand** (add a mirror/raidz vdev of empty disks); add a log (SLOG, 1 disk or a mirror of 2), cache (L2ARC) or special vdev (mirror); turn autoexpand/autotrim on or off |
| Devices of a pool | **Add mirror** (attach a disk to a single disk or a mirror), **Replace** (with an empty disk), **Use space** (`zpool online -e` after larger disks), **Remove** (log, cache and spare only) |
| Datasets | make a snapshot now, a new dataset below it, properties (compression, recordsize, atime, sync, quota) |
| Snapshots | the newest 50, with **Remove**; **automatic snapshots** per dataset (every hour, day or week, keep N) |
| ARC | size, hit rate, and the limit (live and in `/etc/modprobe.d/zfs.conf`) |

Every change takes the same steps as in phase B:

1. ClusterForge makes a dry run against the host and returns the exact command and its warnings.
2. You type the name of what the change touches (the pool, dataset or snapshot, or the node for
   the ARC) and your password.
3. Right before running, the platform asks for the dry run again and stops when the command
   changed. Every run goes to the security log (`disk_change`).

New disks must be empty whole disks. ClusterForge checks that on the host, and nothing passes `-f`.

**Automatic snapshots** (like the periodic snapshot tasks of TrueNAS) are named
`auto-<every>-<YYYYMMDD-HHMM>` (UTC). Of those names only, the newest *keep* stay, and your own
snapshots are never removed. One node of the cluster runs them every 5 minutes, only while
*Allow changes* is on. The schedules are stored in the setting `schijfbeheer_snapshots` (no
migration). Adding a schedule asks for your password.

**Scrubs**: Proxmox (Debian `zfsutils-linux`) already scrubs every pool once a month. The hourly
check warns when the last scrub is older than 35 days, and *Start scrub* runs one now.

**No RAM write cache**, on purpose: it loses data on a power cut. Reads are cached by the ARC
(memory) and optionally by an L2ARC (cache device); synchronous writes can use a SLOG (log
device). The app itself uses tmpfs for transcodes.

## Phase D9: plain storage per library (read in place)

A library is in the blob storage by default (SeaweedFS in the cluster, with 1 to 3 copies per
library). It can instead **read a folder in place**: its files stay plain files in a ZFS dataset,
and the platform only indexes them. This is the NAS map of the NAS sync (`app/nassync.py`,
Admin → Storage) with the new option **Read-only** (`nas_map.read_only`, migration 0072):

- New, changed and removed files in the folder come into the library (the blob is a symlink to
  the file, so the content is stored once).
- Nothing is ever written, renamed or removed in the folder, so it can be a read-only bind
  mount. What you add in the platform stays in the blob storage; what you throw away in the
  platform stays in the folder and does not come back until it changes there; when both sides
  changed a file, the platform keeps its version.
- A folder that is not there holds the round ("is the dataset bound into the container?").

Steps:

1. Set `NAS_DIR` in `/opt/platform/.env` (for example `/mnt/nas`); the app sees it as `/nas`.
2. In *Show ZFS*, **Bind into a container** the dataset, read-only, at `<NAS_DIR>/<folder>` (for
   example `/mnt/nas/films`). Restart the platform once so the app container sees the new mount.
3. In Admin → Storage → NAS maps, turn the library on with folder `<folder>` and **Read-only**.

Protection comes from ZFS (the RAID layout of the pool, scrubs and snapshots), not from SeaweedFS
copies. In the cluster the dataset lives on one node: the platform on the other nodes cannot read
those files unless the folder is also mounted there.

## Phase D10: moving off TrueNAS

TrueNAS keeps its data in one ZFS pool. Its disks can move to a Proxmox host as they are, and
the files then come into the platform with the normal import (Admin → Media → Import). This needs
the ClusterForge actions `pool_import` and `ct_bind_mount` (ClusterForge `docs/zfs-actions.md`).

1. **In TrueNAS**: Storage → Export/Disconnect the pool. Do not tick *Destroy data*. Shut
   TrueNAS down and move the disks to the Proxmox host (or pass the HBA to that host).
2. **Show ZFS** on that node lists the pool under **Moving off TrueNAS**. **Import** runs
   `zpool import <id>` (with a new name when a pool with that name exists). A pool that TrueNAS
   did not export is refused: nothing here ever passes `-f`. The pool is not upgraded, so it can
   still go back to TrueNAS.
3. Its datasets appear under **Datasets**. **Bind into a container** binds the mountpoint of a
   dataset into the platform container (`pct set <vmid> -mpN <mountpoint>,mp=<path>,ro=1`), read
   only by default. Choose a folder below the import folder of the platform, for example
   `<DATA_ROOT>/import/<user>`. You confirm by typing the CT number.
4. Import the files with Admin → Media → Import, then check them in the platform. The pool
   stays as it is; remove the bind mount in Proxmox (Resources → mount point → Detach) when the
   import is done.

The platform container is unprivileged: user N on the host is user N − 100000 inside it. Files of
TrueNAS users are therefore only readable inside when they are readable for everyone. If they are
not, make a dataset copy readable on the host first (for example `chmod -R o+rX` on a snapshot
clone). The platform never changes owners or modes of the pool itself.

## API (phase A)

| Method | Path | Returns |
| --- | --- | --- |
| GET | `/api/v1/schijfbeheer/status` | settings without the secret, `configured`, `writes` (*Allow changes*), `monitor` (last check, error, open problems) |
| POST | `/api/v1/schijfbeheer/test` | Proxmox version and the nodes |
| GET | `/api/v1/schijfbeheer/overview` | per node: disks, ZFS pools, storages, containers with mount points (`?fresh=true` skips the 15 s cache) |
| GET | `/api/v1/schijfbeheer/nodes/{node}/pools/{pool}` | state, status/action text, scan line, last scrub, vdev tree with read/write/checksum errors |
| GET | `/api/v1/schijfbeheer/nodes/{node}/smart?disk=/dev/sdX` | SMART attributes (ATA) or the smartctl text (NVMe) |
| POST | `/api/v1/schijfbeheer/check` | runs the hourly check now and returns `monitor` |

Admins only. A part the token may not read (for example the disks of one node) returns an error
for that part only (`errors.disks`, with the missing privilege); the rest still shows. Disk
`life_left` is Proxmox's `wearout` value: the share of SSD life left, in percent.

## API (phase B)

| Method | Path | Body | Returns |
| --- | --- | --- | --- |
| POST | `/api/v1/schijfbeheer/plan/mount` | `node, vmid, storage, size_gib, path, backup` | the dry run |
| POST | `/api/v1/schijfbeheer/plan/grow` | `node, vmid, key, add_gib` | the dry run |
| POST | `/api/v1/schijfbeheer/plan/pool` | `node, name, devices[], raidlevel, ashift, compression, add_storage` | the dry run |
| POST | `/api/v1/schijfbeheer/apply` | `plan, confirm[], password` | `ok, kind, command, done, upid, restart_needed` |

A dry run is `kind, node, command, confirm_labels, summary, warnings, plan, expires_in`. With
*Allow changes* off, all four return 403 `schijfbeheer_writes_off`. A wrong confirmation is 422
`schijfbeheer_confirm`, a wrong password 401 `schijfbeheer_password` (rate limited per admin), a
plan that no longer matches the host 409.

## API (phase C)

| Method | Path | Body | Returns |
| --- | --- | --- | --- |
| GET | `/api/v1/schijfbeheer/zfs/hosts` | | the hosts ClusterForge has an agent on |
| GET | `/api/v1/schijfbeheer/zfs/nodes/{node}` | | pools with devices, datasets, snapshots, ARC |
| POST | `/api/v1/schijfbeheer/zfs/nodes/{node}/plan` | `action, params` | the dry run (`kind: zfs`); run it with `/apply` |
| GET | `/api/v1/schijfbeheer/snapshot-schedules` | | the automatic snapshots |
| POST | `/api/v1/schijfbeheer/snapshot-schedules` | `node, dataset, every, keep, recursive, password` | the new schedule |
| DELETE | `/api/v1/schijfbeheer/snapshot-schedules/{id}` | | 204 |

Errors from ClusterForge have codes starting with `schijfbeheer_cf_`. For example,
`schijfbeheer_cf_refused` carries ClusterForge's reason in `detail`, and
`schijfbeheer_cf_failed` carries the last lines of the command output.
