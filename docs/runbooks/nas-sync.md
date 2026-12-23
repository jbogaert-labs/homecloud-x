# Two-way NAS sync

Your ordinary files are also on the NAS (TrueNAS) as ordinary files, per user in their own
folder. What you change on the NAS (via SMB or NFS) arrives in the platform within a few minutes,
and the other way round. Decided by the maintainer on 1-12-2026 (proposal "NAS sync per file"). The code is
in `api/app/nassync.py`, the page at /beheer → Storage.

Libraries (movies, series, music, videos) do not take part, not even when they are in someone's
home folder. Per library you choose separately: normal storage (blob) or a **NAS folder** (one
copy, see below). Both can exist side by side.

## How it works

- Each round (every 5 minutes by default, on one node) compares per path the platform, the NAS
  and how it was after the previous round. Whoever changed something wins.
- **New or changed** on one side: to the other side. In the platform the old content becomes a
  version.
- **Changed on both sides**: both stay. The NAS file is added as
  `name (conflict NAS 2026-12-01 1405).ext`.
- **Deleted** on one side: on the other side to the trash (platform) or to
  `<folder>/.verwijderd/<date>/` (NAS). After 30 days it is gone for good there. If it was changed
  on the other side in the meantime, it comes back.
- **Renamed or moved**: recognised by its content, and moved on the other side too (not copied
  again). In the platform it stays the same node, with versions and shares.
- Not synced: the trash, old versions, albums, what others shared with you.

## NAS folder: a library on the NAS (one copy)

Per library at /beheer → Storage → "Libraries on the NAS": the checkbox **On the NAS** and a
folder (default `media/<name>`, e.g. `media/films`, under the same share). Without the checkbox
the library stays in normal storage. Migration 0040.

- The content exists only once: on the NAS. The blob storage only holds a symlink to the file on
  the NAS. What you put into the folder via the share (a movie, a season) arrives in the library
  after a round, without a copy in the platform.
- If the library already has content when you move it to the NAS, that goes to the NAS in the
  first round. Only once it is there and the content is verified (sha256) does the blob become a
  symlink. If it does not fit on the NAS, the sync stops ("not enough space on the NAS").
- Turning it off moves nothing back: the files keep being read from the NAS, only the sync stops.
  The folder can no longer change once something is synced.
- No versions: when a file on the NAS is overwritten, the old content is gone.
- Deleted on the NAS (via the share) is really gone (except in the snapshots or the trash of
  TrueNAS); in the platform it goes to the trash, but without content. Deleted in the platform
  goes to `.verwijderd/` on the NAS (30 days) and stays recoverable that way.
- When the same content also arrives elsewhere in the platform (someone uploads the same movie),
  the blob becomes an ordinary file again, so that file stays intact when the NAS changes.
- Replication per library (blob split) skips the symlinks: the NAS manages its own copies.
- The app (and every node with the app) must see the share at `/nas`, otherwise it cannot open
  those files. The media worker gets the files from the app and needs no mount itself.

**Read only** (migration 0072, disk management D9, see `docs/disk-management.md`): the
*Read only* checkbox reads the folder in place and never writes to it, so it can be a read-only
bind mount (for example a dataset of the former TrueNAS pool). What is new, changed or gone in the
folder comes into the library; what you add in the platform stays in the ordinary storage; what you
delete in the platform stays in the folder and does not come back as long as it does not change
there; on a conflict the platform keeps its version. There is no `.verwijderd/`, and a missing
folder holds the round instead of being created.

## Safety stop

The sync does nothing and reports "Stopped" on /beheer when:

- the folder on the NAS is gone or empty while syncing had already started (the share is not
  mounted);
- more than a quarter of the files (and at least 50) would disappear in one round;
- what the round would write to the NAS does not fit on the NAS.

If it is right after all (you really cleaned up a lot), press **Apply anyway**: the next round
applies it once.

## Setup (single)

1. On TrueNAS: a dataset (e.g. `tank/platform`) with an NFS export to the LXC, with **Mapall
   User/Group** on uid/gid 10001 (the platform's user). Snapshots on that dataset are a good idea.
2. In the LXC (or on the Proxmox host, then passed through to the LXC):
   ```bash
   mkdir -p /mnt/nas/platform
   echo '<truenas-ip>:/mnt/tank/platform /mnt/nas/platform nfs soft,timeo=150,retrans=3,_netdev 0 0' >> /etc/fstab
   mount /mnt/nas/platform && touch /mnt/nas/platform/.test && rm /mnt/nas/platform/.test
   ```
3. In `/opt/platform/.env`: `NAS_DIR=/mnt/nas/platform`, then the normal update. install.sh
   includes `compose.nas.yaml`; the app sees the share as `/nas`.
4. /beheer → Storage → NAS sync: **On**, and the checkbox per user (the folder is named by default
   after the part of the e-mail address before the @).

## In the cluster

Every node with the app mounts the same share on the same path, and the app gets
`PLATFORM_NAS_DIR=/nas` with that mount on it (ClusterForge, like the SeaweedFS mount). Only one
node runs the round at a time (the lock `nas-sync`; see /beheer → Overview → Background work).

## Moving from the blob copy (rsync)

Order, so nothing is lost and the NAS does not fill up:

1. Turn on NAS sync for everyone and wait until the first round is done (/beheer shows the number
   of files per user; compare with Storage).
2. Only then, and only with the maintainer's approval: turn off the rsync task of the blobs in TrueNAS and
   remove the old blob copy. That does not happen by itself and not by the app.

## Problems

- "Stopped: the folder on the NAS is gone": `mount | grep nas` on the node; mount again.
- Errors per file are shown with the user on /beheer (at most 20), and in the app log
  (`nas-sync`).
- A file on the NAS that is still being written (younger than a minute) waits for the next round.
