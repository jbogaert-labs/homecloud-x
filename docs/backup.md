# Backup

All data is in **one folder**: `DATA_ROOT` (`/tank/platform`, or `/opt/platform/data/platform`
without `/tank`; in the quick start the Docker volume `platform-data`). It holds the database
(`platform.db`), your files and the settings the platform keeps itself.

## What to back up

| What | Where | How |
|---|---|---|
| Data and database | `DATA_ROOT` | a filesystem snapshot (ZFS/LVM/Proxmox), or a copy as described below |
| Server settings | `/opt/platform/.env` | copy it along; it holds keys and passwords |
| Face keys (optional) | `/opt/platform/sleutels/gezichten` | only if you use faces; deliberately outside `DATA_ROOT` |

A snapshot of `DATA_ROOT` is a valid backup: the database survives a snapshot like a power cut.
Keep at least one copy on **another machine** (3-2-1 rule).

**Copying without a snapshot** (rsync, restic, tar): `platform.db` changes while you copy it, and
the latest changes are in `platform.db-wal`, so a plain copy of a running platform can be unusable.
Either stop the platform during the copy, or copy in this order:

1. Make a consistent copy of the database; the platform keeps running:
   `docker compose --env-file /opt/platform/.env exec -T platform python -m app.cli db-backup`
   (in `/opt/platform/src/infra/single`). It goes to `DATA_ROOT/backup/platform-<revision>-<time>.db`.
2. Only then copy `DATA_ROOT`, without `platform.db`, `platform.db-wal` and `platform.db-shm`.

Database first, files after: then every file the database knows is in the copy. This database copy
leaves out faces and the image index; the platform scans again after a restore. Merging or naming
people by hand may have to be done again. A snapshot keeps everything.

## Automatic safety copies

- Before every update the install script copies the database to `DATA_ROOT/backup`.
- One-click self-update also copies `platform.db`, `.env` and the current version to
  `DATA_ROOT/backup/zelfupdate-<time>/` (the last 3 are kept) and restores them itself when the
  update fails.

These are a safety net for updates, **not** a backup: they are on the same disk.

## Restore

1. Stop the platform: `cd /opt/platform/src/infra/single && docker compose --env-file /opt/platform/.env stop platform`.
2. Put `DATA_ROOT` (and `.env`) back from your backup. With a copy made by `db-backup`: put it in
   `DATA_ROOT` as `platform.db`, and remove any `platform.db-wal` and `platform.db-shm` next to it.
   Those belong to the old database.
3. Run the install script again; it starts the version that is in `/opt/platform/src`.
4. Check that the database and the files match:
   `docker compose --env-file /opt/platform/.env exec -T platform python -m app.cli blobs-check`.
   *Missing* means the files are older than the database: those files cannot be opened. Files on disk
   *without a reference* only take up space; `blobs-check --opzij` moves them to
   `DATA_ROOT/blobs-los` and deletes nothing.

Try a restore on another machine now and then, for example once a month. Only then do you know that
the backup works.

## One-line install

The data is in the Docker volume `media_platform-data` (the folder name, `media`, plus
`platform-data`; `docker volume ls` shows it), the settings in `/opt/media/.env`. A copy as a
tar archive, with the platform stopped for a moment:

```bash
cd /opt/media
docker compose stop platform
docker run --rm -v media_platform-data:/data:ro -v "$PWD":/backup alpine \
  tar czf /backup/platform-data-$(date +%F).tar.gz -C /data .
docker compose start platform
```

Keep that archive and `.env` on another machine. Restore:

```bash
cd /opt/media
docker compose stop platform
docker run --rm -v media_platform-data:/data -v "$PWD":/backup alpine \
  sh -c 'find /data -mindepth 1 -delete && tar xzf /backup/platform-data-<date>.tar.gz -C /data'
docker compose up -d
```

Logs: `cd /opt/media && docker compose logs platform`.

## Cluster

In a cluster, ClusterForge makes database dumps (*Databases → platform → Dumps*) and restores them.
A dump holds **no files**: those are in SeaweedFS. Replication is not a backup either, because a
deletion or a damaged file is replicated too. So back up both, in this order:

1. The database dump.
2. After that, the platform's folder on SeaweedFS, to a machine outside the cluster.
3. Copy the dump off the node as well, together with the settings and keys.

Restore in a separate environment once a month and run `python -m app.cli blobs-check` there.
