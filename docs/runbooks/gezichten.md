# Runbook: faces

Recognising faces automatically: the platform looks for faces in the own photos of whoever switches
it on, and suggests who it is ("Is this Eva?"). Nothing is confirmed automatically. The computing
happens in the `analyse` container; how it works, how to switch it on and off and what each message
means is in [analyse.md](analyse.md). This runbook is about the faces themselves: what is stored,
the consent, the encryption, erasing, backups and snapshots (with the keys folder), the status,
`analyse-bench` and `analyse-kwaliteit`, and the law.

**Since 0.8.1 the analysis is on by default, and faces are off per user.** The install script
starts the `analyse` container; each user then switches faces on themselves under Account → Photos.
Until they do, nothing happens with their photos. The quality has not been measured yet and the
thresholds are provisional (below, `analyse-kwaliteit`). With `ANALYSE=uit` the container does not
run, and then the web shows nothing about faces: no switch, no suggestions, on `/beheer` only that
the analysis is off. The app then creates no rows, no jobs and no files for faces.

Everything below happens in the container's (the LXC's) Console, as root, unless it says "on the
Proxmox host". `dc` is the function from the README (Handy commands).

## What is stored

Only for owners who have faces on, and only for their own photos (Choice 69: a photo someone else
put in your folder, only if that person has it on too; through a public link never).

| What | Where | Content |
|---|---|---|
| a found face | `face` in `platform.db` | the photo, the box (part of the photo), YuNet's score, and the vector: 128 numbers from SFace, **encrypted** (540 bytes) |
| a choice | `face_person` | yes, no or do not show, with the person; also the rejections ("no, not Anna") |
| the status per photo | `face_scan` | waiting, busy, done, skipped or failed (with a code), and with which version |
| the status per owner | `face_owner` | whose turn it is, the last grouping round, whether erasing is in progress |
| the key per owner | `SLEUTELS_ROOT` (default `/opt/platform/sleutels/gezichten`), in the app at `/keys` | one file `<id>.key` per owner: 32 random bytes, `0600`, owned by uid 10001 |
| a confirmed person on a photo | `photo_person` (people) | just like a person you named by hand; this stays after "off" |

- **No crops on disk.** The app makes a face's crop from the photo's preview on every request, only
  for the owner, with `Cache-Control: no-store`.
- **Never outside**: no vector, no comparison score, no key, in any API response, log, error message
  or event. The administrator only sees counts.
- **Space**: ±0.8 kB per face in the database (`/beheer` shows the total).

## Consent

- Per user, **off** by default. Switch it on under Account → Photos → "Recognise faces in my
  photos". First a dialog explains what happens (Choice 66): that it is biometric data, also of
  people on your photos who chose nothing themselves; that the numbers are stored encrypted on this
  server; that the administrator can technically get at them; what happens with copies; and that
  "off" erases everything.
- The administrator can forbid it for everyone: `/beheer` → Search and photos → Faces → "Allow face
  recognition" off. That erases everyone's faces, and whoever had it on is off afterwards. Allowing
  it again switches nobody on.
- A guest cannot switch it on.

## Encryption

- Every vector is encrypted with AES-256-GCM, with a key of its own per owner; the face's id is part
  of the encryption, so a vector copied to another row does not open. Only the app uses the key. The
  `analyse` container gets the vectors decrypted in a sealed piece of memory (memfd) and never sees
  a key.
- The key is created with an owner's first vector.
- A row that cannot be decrypted (no key, another key, broken) counts as erased; that photo gets a
  new scan.

## Erasing

| What | What goes | What stays |
|---|---|---|
| "off" by the user | first the key (gone, and the folder synced), then all rows in `face`, `face_person`, `face_scan` and `face_owner` of that owner | people and `photo_person` (what you named or confirmed yourself) |
| "forbid" by the administrator | the same, for everyone | same |
| "Erase unnamed faces" (on `/fotos/personen`) | the faces without a yes | the confirmed faces |
| "do not show" | that face's vector | the box, so it does not come back |
| erasing a person | the faces with yes on that person become "do not show", without vector | — |
| permanently erasing a photo | its faces | — |

- The database runs with `secure_delete`: erased rows are overwritten, also in the WAL. That is
  SQLite; on PostgreSQL (the cluster) it is different, see [In the cluster](#in-the-cluster).
- If someone has the database open for reading at that moment, `/beheer` says "erasing waits for a
  reader"; the job retries until it succeeds. A restart halfway finishes it.

## Backups and snapshots

**What the platform makes itself** (`app.cli db-backup`, and `install.sh`'s backup before an update)
contains **no** faces: the copy empties `face`, `face_person`, `face_scan` and `face_owner`, without
journal, before it is finished. After restoring such a copy there are no faces; whoever had it on
gets a new scan, and confirmed people come back as yes via their box. How long that scan takes is
an estimate: ±2.2–2.5 hours per 55,000 photos on one core (from the design). Only the container
itself was measured, in the sandbox: 1,043 photos per minute per core with one face, on `9228eb6`.
On your CPU `analyse-bench` tells you (below).

**What you make yourself** (the ZFS snapshots of `/tank`, the offsite copy) contains the face rows
until that copy is gone, with encrypted vectors. After "off" they can no longer be read there,
**as long as the keys folder is not in that copy**. That is why `SLEUTELS_ROOT` is outside `/tank`:
a snapshot of only the data does not have the keys.

### Keeping the keys folder out of snapshots and backups

On the LXC `/opt/platform` is on the root disk. A backup of the **whole** container (vzdump) and a
snapshot of the container in Proxmox take the root disk along, so the keys too. In such a copy from
before "off", old vectors stay readable until you throw that copy away. This keeps the keys out of
the backups [not tested in the sandbox: there is no Proxmox there]:

1. **In the container**: stop the app and move the keys folder aside. `dc stop` keeps the app
   stopped even after a container restart (`restart: unless-stopped`):

   ```bash
   dc stop platform
   mv /opt/platform/sleutels /opt/platform/sleutels.oud
   ```

2. **On the Proxmox host**: a mount point of its own on `/opt/platform/sleutels`, with **Backup
   off** (vzdump then skips it). In the web interface: the container → Resources → Add → Mount
   Point; a storage of your choice (1 GB is plenty: 32 bytes per user), Path
   `/opt/platform/sleutels`, and the **Backup** tick off. Or by hand, with the container off (`<id>`
   is your container, `local-zfs` your storage):

   ```bash
   pct shutdown <id>
   pct set <id> -mp1 local-zfs:1,mp=/opt/platform/sleutels,backup=0
   pct start <id>
   ```

3. **In the container**: put the keys back on the mount point, let the script check them (owned by
   10001, `0700`, no symlink) and start the app, then throw the old folder away:

   ```bash
   cp -a /opt/platform/sleutels.oud/gezichten /opt/platform/sleutels/
   ls -ln /opt/platform/sleutels/gezichten   # every file 0600 and owned by 10001
   curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/claude/stappenplan-uitwerken-lu4uv3/infra/single/install.sh | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 bash
   rm -rf /opt/platform/sleutels.oud
   ```

   Container backups from before this step still have the old folder; they stay readable until you
   throw them away.

4. **Container snapshots in Proxmox** take every mount point along, even with Backup off. If you
   make them (for example before an update), throw them away as soon as you no longer need them:
   until then the faces from before "off" stay readable in them.

Whoever administers the server can read the keys while the app is running. The text shown when
switching it on says so too.

## Reading the status

- **A user** sees on `/fotos/personen` the line "Searching faces: 120 of 5,400 photos", "Done: …
  faces in … photos", or "Waiting for the analysis" (the container is not there).
- **The administrator** sees on `/beheer` → Search and photos → Faces: the status of the analysis
  and the models (with "sha256 matches"), the limits, the number of users with faces on, the
  `analyse` queue (waiting, in the last hour, failed per code, what it waits for), the total, the
  speed, whether erasing waits, and the quality. No names, no faces.
- **The container**: `dc exec -T platform python -m app.cli analyse-status` (see
  [analyse.md](analyse.md), Reading the status).
- **Failed**: "Retry failed" on `/beheer` puts the failed photos back in the queue. A photo that
  cannot be read (`unreadable`) or an answer that does not add up (`bad_output`) is not retried by
  the queue by itself; a timeout is, three times.
- **One photo**: in the viewer, info panel, row Faces → "Search again" puts that photo at the front.

The search yields: when two or more video conversions are running, OnlyOffice starts, or `/beheer`
is paused, the queue waits (`/beheer` says on what).

## How fast is it on this CPU: `analyse-bench`

```bash
dc exec -T platform python -m app.cli analyse-bench            # 200 generated photos
dc exec -T platform python -m app.cli analyse-bench --fotos 50 # faster, less precise
```

Sends generated photos of 1024 × 768 (noise, a gradient, a landscape; without a face) through the
real container, as the scan does. Output: ms per photo, photos per minute, and how long what is
waiting now will take. The result also shows on `/beheer` (Speed). It does not measure the time per
extra face: generated photos have no face. In the sandbox that was 29.4 ms per face on `9228eb6`; an
earlier measurement gave 23.2–29.5 ms. Exit code 0 with a result, 1 when nothing was measured (the
analysis is off, unreachable or busy; the reason is on stderr). Run it when the queue is empty or
paused: otherwise it waits for the scan.

## How good is it: `analyse-kwaliteit`

**The quality has not been measured**, not for 0.8.1 either. In the sandbox there are no real faces
(decided 2026-11-17: no NASA photos in CI), so the thresholds are provisional: **0.50** for groups
and **0.45** for a suggestion (stricter than OpenCV's 0.363), in `app/people/faces/drempels.py`.
`/beheer` says "not measured" until this command has run. Two gates of the design have no tooling:
"exactly the right face found on ≥ 95% of the portraits" and "the chosen colour order ≥ 0.05 higher
than the other". They stay at "not measured, no tooling": that tooling will not come. What can be
measured, you measure below.

```bash
dc exec -T platform python -m app.cli analyse-kwaliteit
```

Measures on the LXC, against your own yes and no (nothing leaves the LXC; only numbers):

- **precision** of the suggestions: the faces with a yes in five parts, each part in turn as
  unknown; a suggestion for the right person counts as correct. Gate: ≥ 95%.
- **purity** and **recall** of the "Who is this?" groups over the faces with a yes. Gates: ≥ 90%
  and ≥ 80%.
- with a no: how often the model would suggest the rejected person again.

At least 20 faces with a yes are needed (for one owner); otherwise it says "too few to measure".
Exit code 0: the gates are met; 3: measured, but not met; 1: nothing measured. The result shows on
`/beheer` (Quality). If it does not meet the gates, the thresholds should be different; that is a
change in the code (with a higher `FACES_VERSION`, after which the platform searches everything
again), not something for the LXC.

## A new version

When the models or the thresholds change, `FACES_VERSION` goes up. After the update the platform
searches all photos again: the open faces are replaced, a yes comes back via the box, and "do not
show" stays hidden. Rejections start over.

## Back to 0.8.0

As in [analyse.md](analyse.md), "Back to 0.8.0". `db-downgrade 0010` removes the tables of faces
(0011) and image (0012); the keys and the models stay in place. People and who is on a photo
(`photo_person`, from 0010) stay too, as does the per-user faces switch. Going forward again starts
with empty tables: whoever had faces on gets a new scan in the next round (every hour).

## In the cluster

On PostgreSQL in the ClusterForge cluster (from 0.8.2; the analysis there:
[analyse.md](analyse.md#in-the-cluster-postgresql-from-082)):

- **The keys are on every node** in `/var/lib/cf-platform/sleutels/gezichten`, not on the shared
  data. The `platform-sleutels` sync copies them every minute from the node with the VIP to the
  other nodes, with deletion, only if `platform-ctl.sh sleutels-klaar` succeeds
  ([cluster.md](cluster.md#the-face-keys)).
- **"off" by a user** first erases the key on the node with the VIP, then the rows. Within a minute
  the sync also removes the key from the other nodes. If `sleutels-klaar` fails (for example because
  another owner misses their key), it stays there until that is solved: after "off" check that the
  sync is green.
- **Erasing without `secure_delete`.** Only "off", "forbid" and erasing a user remove the key; every
  old copy of a vector is then unreadable. With "do not show" (and back), "Erase unnamed faces",
  erasing a person and permanently erasing a photo, the key stays. The old encrypted vector can then
  still exist for a while: in old row versions (until `VACUUM`), in the WAL, on the replicas and in
  ClusterForge's dumps. A decision on that is still open.
- **Backups.** The platform's dump (`platform-ctl.sh db-backup`) empties the face tables.
  ClusterForge's database component dumps do not: the vectors are in them, encrypted. The keys are
  in no dump.

## The law (GDPR)

Faces are biometric data, also of people on your photos who chose nothing themselves. For use in
your own household the household exemption of the GDPR probably applies. If you use the platform
for others (a club, customers), it concerns special categories of personal data (article 9): then
you need explicit consent from whoever is on the photos. This has not been checked by a lawyer.
