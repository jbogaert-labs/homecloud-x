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
| D9 | Plain or blob storage per library (blob default: an extra SeaweedFS volume on every node) | yes |
| D10 | Moving data off an existing TrueNAS pool | yes |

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

## API (phase A)

| Method | Path | Returns |
| --- | --- | --- |
| GET | `/api/v1/schijfbeheer/status` | settings without the secret, `configured`, `writes: false`, `monitor` (last check, error, open problems) |
| POST | `/api/v1/schijfbeheer/test` | Proxmox version and the nodes |
| GET | `/api/v1/schijfbeheer/overview` | per node: disks, ZFS pools, storages, containers with mount points (`?fresh=true` skips the 15 s cache) |
| GET | `/api/v1/schijfbeheer/nodes/{node}/pools/{pool}` | state, status/action text, scan line, last scrub, vdev tree with read/write/checksum errors |
| GET | `/api/v1/schijfbeheer/nodes/{node}/smart?disk=/dev/sdX` | SMART attributes (ATA) or the smartctl text (NVMe) |
| POST | `/api/v1/schijfbeheer/check` | runs the hourly check now and returns `monitor` |

Admins only. A part the token may not read (for example the disks of one node) returns an error
for that part only (`errors.disks`, with the missing privilege); the rest still shows. Disk
`life_left` is Proxmox's `wearout` value: the share of SSD life left, in percent.
