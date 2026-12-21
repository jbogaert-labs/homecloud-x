# Runbook: replication per library

Jonas (24-11-2026): "Make replication configurable per folder/library (e.g. Movies x2, Series x3),
next to the current cluster-wide 3 copies". This replaces the fixed rule of phase 11 (movies and
series on 2, `blobs-media/`).

This runbook is only about the cluster (SeaweedFS). On the single install it makes no sense:
there is one disk, and everything stays in `blobs/`.

## What it does

On /beheer → Media → Libraries the admin chooses **Copies in the cluster** per library: "Default
(N)", 1, 2 or 3. Default is what the cluster itself gives (`PLATFORM_BLOB_DEFAULT_COPIES`, default
3). The choice is in the database (`media_library.copies`, migration 0019) and can also be set via
the API (`PATCH /api/v1/admin/media/libraries/{id}` with `{"copies": 2}`, or `null` for the
default).

The app stores each file by its content (`blobs/ab/cd/<sha256>`), not by its place in the tree.
SeaweedFS can give a different replication per folder. Therefore the app puts content with a
different number than the default in its own folder next to `blobs/`:

| Folder | Copies | Rule in SeaweedFS |
|---|---|---|
| `blobs/` | the default (master and filer, now `002` = 3) | none (the default) |
| `blobs-r1/` | 1 | collection `r1`, replication `000` |
| `blobs-r2/` | 2 | collection `r2`, replication `001` |
| `blobs-r3/` | 3 | collection `r3`, replication `002` |

The target of a content is **the highest number over all its references** (files, older versions,
also what is in the trash):

- a file in a library counts with that library's copies ("Default" counts as the default; if a
  library is inside another, the highest);
- a file outside every library counts as the default.

So: a movie in Movies (x2) is on 2 copies. If the same movie is also in someone's own folder, it
stays on 3. An episode in Movies (x2) and in Series (x3): 3. Every kind of library counts (movies,
series, music, videos): the choice is per library.

`api/app/blobsplit.py` moves the content: every hour, at start, and a minute after a change on
/beheer. A move is a new copy in the right folder (a new write, so SeaweedFS applies that folder's
rule; renaming would keep the old replication), then under the storage lock a second check,
putting the copy in place and the old one in `<folder>/.weg/`. It stays there for a day (a running
stream keeps reading) and then goes. New uploads and downloads always land in `blobs/` first and
move in the next round. A first round after setting Movies to 2 thus copies all movies once: that
takes a while and temporarily needs space for an extra copy per movie.

What is still in phase 11's `blobs-media/` (only when `PLATFORM_BLOB_SPLIT` was already on there)
stays readable and moves to its right place. A library without choice is on "Default" after the
update: if you want to keep the movies on 2 copies without them going back to `blobs/` first,
start this version with `PLATFORM_BLOB_SPLIT=false` first, set Movies and Series to 2 on /beheer,
and then turn it on again (the setting Copies per library in ClusterForge, or
`PLATFORM_BLOB_SPLIT`). After that the phase 11 rule may go:
`printf 'fs.configure -locationPrefix=/blobs-media/ -delete -apply\n' | weed shell -master=127.0.0.1:9333`
(only when `blobs-media/` is empty outside `.weg/`).

Without `PLATFORM_BLOB_SPLIT=true` nothing moves. The choice on /beheer is still stored, and
/beheer then says the setting only works in the cluster. Reading always works: the app looks in
`blobs/`, then in whichever of `blobs-r1/` to `blobs-r3/` exist, then in `blobs-media/`.

## Setting up the cluster

ClusterForge's `media-platform` template does this itself, from ClusterForge PR #163 (setting
**Copies per library (platform 0.8.3)**):

- the mount (`cf-platform-mount.service`) no longer passes `-replication`: that won over every
  rule per folder. The default of master and filer (the setting Replication, now `002` = 3) stays;
- `platform.env` gets `PLATFORM_BLOB_SPLIT=true` and `PLATFORM_BLOB_DEFAULT_COPIES` (3 with `002`,
  2 with `001`), and `platform-cluster.yaml` gives them to the app;
- `platform-ctl.sh up` sets the rules per folder on the VIP node before the start, when they are
  missing or different (`platform-ctl.sh mapregels`; `--check` only looks):

  | Folder in the filer | Collection | Replication |
  |---|---|---|
  | `/blobs-r1/` | `r1` | `000` |
  | `/blobs-r2/` | `r2` | `001` |
  | `/blobs-r3/` | `r3` | `002` |

  If that fails, the platform starts without moving (`PLATFORM_BLOB_SPLIT=false` for that start)
  and `up` says how to fix it: `platform-ctl.sh mapregels`, then `systemctl restart cf-platform`.
  `platform-ctl.sh status` then shows an orange "Rules per folder";
- `platform-ctl.sh replicatie` only converts the volumes without collection, so r1, r2 and r3 stay
  as they are, and `--check` stays green.

The mount uses `-filer.path=/`, so `/srv/platform-data/blobs-r2` is `/blobs-r2/` in the filer.
`000` is one copy (if the node goes, the content is gone: only for what you can fetch again),
`001` two copies on different nodes (with 3 nodes that survives losing one node), `002` three.

The rollout order (together with the platform, once): Dump now; roll out the template with Copies
per library on (Apply restarts the mount on every node, the VIP node last); Update platform; then
choose the libraries on /beheer. The app log then has `blobsplit: aan, standaard 3 kopieën`.

**Without that template** (by hand, on one node; `weed shell` is
`weed shell -master=127.0.0.1:9333`): restart the mount without `-replication` (the other nodes
first, the VIP node last), set the three rules with
`printf 'fs.configure -locationPrefix=/blobs-r2/ -collection=r2 -replication=001 -apply\n' | weed shell -master=127.0.0.1:9333`
(and likewise for r1 with `000` and r3 with `002`), and `PLATFORM_BLOB_SPLIT=true` and
`PLATFORM_BLOB_DEFAULT_COPIES` in the app's environment. Set the rules before you start the
platform with `PLATFORM_BLOB_SPLIT=true`: a copy that landed in `blobs-r2/` without a rule keeps
the default until it is written again.

**The libraries**: on /beheer → Media → Libraries choose the copies per library (e.g. Movies 2,
Series Default) and press Save per row. A minute later the round starts.

## Checking

- The app log after a round:
  `blobsplit: {'naar_blobs': 0, 'naar_r1': 0, 'naar_r2': 812, 'naar_r3': 0, 'weg': 0, 'afgebroken': 0}`
  (how much content moved to which folder, how many old copies are gone from `.weg/`, and how many
  copies stuck halfway at a restart were cleaned up from `.tmp/`). A line
  `blobsplit: … niet naar blobs-r2: …` says which content failed; the next round retries.
  `… klopt niet (SHA-256)` means the source itself is broken: it stays where it is.
  `blobsplit: … in blobs-r2 is stuk; opnieuw kopiëren`: a copy that was already in place but not
  intact (after a power failure); the good copy stays until an intact one lies next to it.
- The volumes: `printf 'volume.list\n' | weed shell -master=127.0.0.1:9333 | grep -c 'collection:"r2"'`
  gives volumes, with `replica_placement:1`; those of `r1` have none (`0`), the volumes without
  collection `2`.
- The folders: `ls /srv/platform-data` shows `blobs-r2` (and the others in use).
- `platform-ctl.sh replicatie --check` stays green, and `platform-ctl.sh status` shows "Rules per
  folder" as ok.

## Rolling back

**One library back to the default:** choose "Default (N)" on /beheer. A minute later the content
goes back to `blobs/` (a new write: 3 copies again).

**Completely off:**

1. Set every library to "Default", let a round run, and check that nothing is left:
   `find /srv/platform-data/blobs-r? -type f -not -path '*/.weg/*' -not -path '*/.tmp/*' | wc -l`
   gives `0`.
2. Wait a day (then the app cleans up `.weg/` itself), or remove the `.weg` folders yourself after
   a day.
3. `PLATFORM_BLOB_SPLIT=false` in `platform.env`, restart the platform.
4. Remove the rules:
   `printf 'fs.configure -locationPrefix=/blobs-r1/ -delete -apply\n' | weed shell -master=127.0.0.1:9333`
   (and likewise for `/blobs-r2/` and `/blobs-r3/`). With the template: first turn off Copies per
   library (Apply); otherwise `up` sets the rules again at the next start.

If you turn off `PLATFORM_BLOB_SPLIT` without step 1, whatever is in `blobs-r1/` to `blobs-r3/`
stays readable there (at that folder's number of copies), but no longer moves.

**Back to an older version** (`db-downgrade 0018` or lower): an older version does not look in
`blobs-r1/` to `blobs-r3/`. So do step 1 above first. `db-downgrade` says so too. The choices per
library go away with the downgrade.

**Changing the default** (e.g. master and filer to `001`): `PLATFORM_BLOB_DEFAULT_COPIES` must
always equal what the cluster gives for `blobs/`. With a different default the content of
libraries on "Default" does not move (it stays in `blobs/`), but a library on 3 then goes to
`blobs-r3/`. What is already in `blobs/` keeps the old replication until it is written again
(`fs.configure` and the default apply to new writes).
