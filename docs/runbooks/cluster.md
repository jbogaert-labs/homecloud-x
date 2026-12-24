# Runbook: updating and rolling back the platform in the cluster

This runbook belongs to the ClusterForge template **media-platform 1.0.0** as it is now. The
platform runs there as the service `cf-platform`, only on the node with the platform's VIP. Every node
has its own image `cf-platform:local`, built from the commit that is set under **Version** in
ClusterForge.

ClusterForge itself builds and restarts nothing on a new Version. The help text at Version says it
does, but that is wrong: Apply only puts the new version into two scripts on the nodes. That is why
there are two commands of our own:

- **Platform bijwerken** (update) ([infra/cluster/platform-bijwerken.sh](../../infra/cluster/platform-bijwerken.sh))
- **Platform terug** (roll back) ([infra/cluster/platform-terug.sh](../../infra/cluster/platform-terug.sh))

They are tested on a simulated cluster of three nodes
([infra/cluster/tests/test_cluster_scripts.sh](../../infra/cluster/tests/test_cluster_scripts.sh), in
CI in the `infra` job). They have not run on real nodes with keepalived, systemd and Docker yet.

0.8.2 adds two things: a way back that rolls the database back with the new image (`db-downgrade`), so
no data is lost, and the analysis (faces and search by image) in the cluster. The steps from 0.8.1 to
0.8.2 and back are in [From 0.8.1 to 0.8.2](#from-081-to-082). The face keys:
[The face keys](#the-face-keys).

The number of copies per library (e.g. Films x2, Series x3) and what that needs in SeaweedFS and the
template: [replicatie.md](replicatie.md).

ClusterForge itself opens at http://clusterforge.example.com:8080 (ClusterForge's VIP). `platform-ctl.sh` below is `/usr/local/lib/clusterforge/platform-ctl.sh`
on a node.

## Once: the two commands in ClusterForge

Do this twice, once per script:

1. **Commands** (under Rollout and maintenance) → **New command**.
2. **Name**: `Platform bijwerken` (the second time `Platform terug`).
3. **As user**: `root`.
4. **Limit (min)**: `60` (3600 s per node). A `docker build` of the platform takes long.
5. Paste the whole content of `infra/cluster/platform-bijwerken.sh` (the second time
   `platform-terug.sh`) into the script field, from the commit you are going to. Include the first
   line `#!/bin/sh`.
6. **Save**.

If a new version of a script comes later: open the command, paste the new text and **Save**.
ClusterForge keeps the old one as a revision.

This is how you run a command, every time:

1. Open the command → **Run…** → **Whole cluster** → pick the cluster.
2. Leave **"Continue on the next nodes if it fails on a node"** off. That tick is not saved: check it
   every time.
3. **Run on … nodes** (all nodes of the cluster). For a production cluster ClusterForge first asks for
   the name.
4. Follow the output through the link to the task.

ClusterForge runs the command node by node: first the nodes without VIP, the nodes with a VIP (also
the database's) last. If it refuses or fails on a node, the run stops there. The following nodes are
then not touched.

If the platform's VIP and the database's VIP each sit on a different node, the node with the
database VIP sometimes comes after the platform's. That is why every node reports in
`/srv/platform-data/.cf-platform-bijwerken` which version it has. The node with the platform's VIP
only touches the database once every other node is that far. See
[Two runs](#two-runs-nog-niet-and-nog-niet-klaar).

The scripts read the VIP and the version on the node itself, and the database from
`/etc/clusterforge/platform.env`. There is no password in the command and they print none. Do not put
one in yourself either.

## Beforehand, every time (only looking)

1. **`pg_dump`, `pg_restore` and `psql` on every node**, in the PostgreSQL server's major version or
   newer. The template does not install them. Checking works with a separate command on the whole
   cluster (for example a third saved command `Platform vooraf`, as root):

   ```sh
   #!/bin/sh
   for t in pg_dump pg_restore psql; do command -v "$t" || echo "$t ontbreekt"; done
   pg_dump --version 2>/dev/null
   df -h /var/lib/docker
   exit 0
   ```

   If one is missing, do not update. Then `postgresql-client` must go into the template (a new
   package: discuss first). Every node, because the VIP can move.
2. **Free space**: at least 5 GiB free on `/var/lib/docker` of every node. The new image goes next to
   the previous one.
3. **Extra safety net**: **Databases** → the platform's database → **Dumps** → **Dump now**. Platform
   bijwerken makes a dump itself too; this one is separate, in ClusterForge.
4. **Never prune images on a platform node.** **Docker** → **Prune** → "Images without container",
   **Docker** → **Images** → **Remove unused**, under **Updates** "prune unused images" and when
   cleaning a disk "Unused Docker images and build cache" each remove every image no container uses.
   That is `cf-platform:vorige` (then Platform terug no longer works) and on the nodes without VIP even
   `cf-platform:local` (then that node must build first before the platform can start there).

## Updating

1. **Clusters** → the cluster → **Specification** → **Change…** → **Version**: the full commit hash
   of the new version (40 characters). A branch name works too, but then every node builds whatever is
   on the branch at that moment. → **Apply**. Nothing is built or restarted yet.

   If on Apply you see the message "An earlier revision is not yet on all nodes. Apply will therefore
   reapply all template steps on every node.", do not continue. Then ClusterForge builds and restarts
   itself, with at most 10 minutes per step, without `cf-platform:vorige` and without a dump for
   Platform terug. First make sure the current revision is on all nodes.
2. **Commands** → **Platform bijwerken** → run on the whole cluster (see above).
3. Check: open the platform in the browser and log in. `https://<domain>/api/v1/info` shows the new
   version.

What Platform bijwerken does on every node:

- the checks from the table [When a command refuses](#when-a-command-refuses);
- it prints the versions: the Version from ClusterForge, the current image, what is running;
- it only builds if code or image do not match the Version. The image from before is kept as
  `cf-platform:vorige`;
- a node without VIP is then done;
- the node with the platform's VIP first checks whether every other node already has the Version. If
  not, it does nothing (see [Two runs](#two-runs-nog-niet-and-nog-niet-klaar));
- the node with the VIP first makes a dump of the database, and only then builds. That also applies if
  `cf-platform` is not running there at that moment: keepalived then starts it with the new image,
  and the app migrates the database at start;
- then the node with the VIP restarts the platform, if something changed (with another dump, just
  before the restart), and waits until the app answers (at most 15 minutes). The platform is briefly
  away during the restart.

The dumps go to `/var/backups/cf-platform` (the 5 newest stay there). With a new image the last of
those dumps is also kept as `/var/lib/cf-platform/bijwerken/voor-update.dump`, with in
`voor-update.info` from which to which version. Platform terug uses it. A restart without a new image
(for example after another setting in ClusterForge) leaves `voor-update.dump` alone.

Running it again is safe: if everything is already on the Version, it does nothing.

If the build fails, the platform is not touched and the node keeps the old image. Fix the cause
(often: the Version does not exist, no network, disk full) and run again. If the app does not answer
after the restart: see below.

## From 0.8.1 to 0.8.2

In two steps, so each step can be rolled back separately: first the platform, then the template.

**First this, about the analysis.** ClusterForge `main` already sets `PLATFORM_ANALYSE_POSTGRES=true`
since `26879dd` (ClusterForge PR #162), in `/etc/clusterforge/platform-analyse.yaml`. That applies as
soon as the parameter **Gezichten en zoeken op beeld** (faces and search by image) is on, and that is
the default. The key sync with deletion (behind `sleutels-klaar`) only comes with PR #163. If 0.8.2
starts with the analysis on and the old sync, a user's key stays on the other nodes after "off": their
faces are then not really gone. That is why the parameter is off from step 2 to step 3. With a
ClusterForge from before `26879dd` that is not needed, but not wrong either.

ClusterForge does not restart the platform when only a parameter changes (only the changed files go to
the nodes). That is what `platform-ctl.sh restart-if-changed` is for: run it as a separate command on
the whole cluster. It only does something on the node where the platform runs, and only if something
changed: first a dump, then the restart.

1. **Beforehand** as above. If the analysis goes on: 12 GB RAM or more per node (16 is better).
2. **The platform**: **Change…** → Version = the commit of 0.8.2 and **Gezichten en zoeken op beeld**
   off → **Apply**. Then **Platform bijwerken** (see [Updating](#updating)). That restarts the
   platform with 0.8.2 and the analysis off. The app migrates 0012 → 0013 → 0014. 0013 takes seconds;
   0014 fills the search index, a few minutes for a large library. Check: the browser,
   `platform-ctl.sh status`, and `/beheer` → Search shows the PostgreSQL index. Under Faces `/beheer`
   says "Analyse: uit (ANALYSE=uit)". That is how it should be. Nothing is lost: 0.8.1 did not run the
   analysis on PostgreSQL yet. If PR #163 is already on the cluster, the parameter may stay on. Check
   with a separate command: `grep -c sleutels-klaar /usr/local/lib/clusterforge/platform-ctl.sh` then
   gives more than 0 on every node.
3. **The template**: update ClusterForge to the version with PR #163. Make a dump first (**Dump now**,
   as in "Beforehand"): the **Apply** that follows restarts the platform on the node with the VIP
   without a dump (the mount unit changes). Then the cluster → **Apply**, with the parameter still off.
   That brings the key sync with deletion behind `sleutels-klaar`, the container limits and
   `BindsTo=keepalived`. Then **Change…** → **Gezichten en zoeken op beeld** on → **Apply**, and
   `platform-ctl.sh restart-if-changed` (see above). Now the analysis is on, with
   `PLATFORM_ANALYSE_POSTGRES=true` and the sync that deletes.
4. **Check**: on the node with the VIP `platform-ctl.sh compose exec -T platform python -m app.cli
   analyse-status` (first line `Analyse: ok`, with the limits). A user switches faces on (Account →
   Photos). The app creates their key at the first face the scan finds; a minute later it is on every
   node and the `platform-sleutels` sync is green (see [The face keys](#the-face-keys)).
5. **Once the [manual failover test](#the-manual-failover-test).**

Back, from the last step to the first:

- **Only the template bad** (step 3): first **Change…** → **Gezichten en zoeken op beeld** off →
  **Apply**, and `platform-ctl.sh restart-if-changed`: the platform restarts with the analysis off.
  Only then ClusterForge back to the previous version and the cluster → **Apply**. In that order:
  ClusterForge `main` sets `PLATFORM_ANALYSE_POSTGRES` itself (`26879dd`), with the sync that does not
  delete. Nothing is lost: the faces, the vectors and the keys stay.
- **0.8.2 itself bad**: **Platform terug** with `MET_DATABASE=downgrade` (first choice; see
  [Rolling back](#rolling-back)). The 0.8.2 image first rolls the database back to 0012; what entered
  the database since the update stays. Gone are the search index (0014) and the photo places (0013).
  Then Version = the commit of 0.8.1 and **Apply**. If the template from step 3 is already there, roll
  it back too: 0.8.1 does not know `sleutels-check`, so the key sync reports an error every minute (it
  then copies and deletes nothing: safe, but loud).
- **If the downgrade fails**: Platform terug with `MET_DATABASE=ja`. That restores `voor-update.dump`:
  what entered the database since the update is then gone (`voor-terug.dump` keeps that state).
- **Last safety net**: the dump from "Beforehand" (see
  [Last safety net](#last-safety-net-the-clusterforge-dump)).

## The face keys

From the 0.8.2 template. Every owner with faces on has a key: one file in
`/var/lib/cf-platform/sleutels/gezichten` on the node itself. Not on the shared data and not in the
database. Only the node with the VIP writes there (the app runs there).

- **The `platform-sleutels` sync** copies that folder every minute from the node with the VIP to the
  other nodes, with deletion: a key that is gone on the node with the VIP ("off") also goes elsewhere.
- **Only behind `platform-ctl.sh sleutels-klaar`.** That runs first, on the sending node. It only
  succeeds if that node has the VIP, `cf-platform` runs there, the folder is a real folder owned by uid
  10001 (no symlink), and `python -m app.cli sleutels-check` gives 0. Otherwise the sync copies and
  deletes nothing. On a node without the platform's VIP (like the one with only the database VIP) and
  right after a failover, ClusterForge counts the run as skipped, not as failed.
- **Never a new key while there are still encrypted faces.** If a key is missing, that owner's scan
  waits and `/beheer` says "key missing".
- **Checking** on the node with the VIP: `platform-ctl.sh compose exec -T platform python -m app.cli
  sleutels-check`. Exit code 0: every owner with encrypted faces has a key that opens them. 1:
  something is wrong; the output says what (counts only). The same number of keys on every node: a
  separate command on the whole cluster with `ls /var/lib/cf-platform/sleutels/gezichten | wc -l`.
- **A key that is only on another node** (a failover right after an owner's first face, before the
  sync): `sleutels-check` gives 1 and the sync reports an error, without deleting anything. Copy the
  file `<id>.key` from that node to the same folder on the node with the VIP (permissions 0600, owner
  10001). Then the sync is green again.
- **The dumps.** The platform's dump (`platform-ctl.sh db-backup`, also the one from Platform
  bijwerken) empties the face tables (`app.cli backup-wipe-tables`). ClusterForge's database component
  dumps cannot: the vectors are in them, encrypted. The keys are in no dump.

What "off" and erasing on PostgreSQL do and do not remove: [gezichten.md](gezichten.md#in-the-cluster).
The analysis in the cluster: [analyse.md](analyse.md#in-the-cluster-postgresql-from-082).

## The manual failover test

Once after the update to 0.8.2, and after a big change to the template. Not yet run on real nodes. The
failover of the database itself: [failover-test.md](failover-test.md).

1. **Beforehand**: a user has faces on and the scan ran (`/fotos/personen` shows faces). The
   `platform-sleutels` sync is green, and every node has the same number of keys (see above). Note
   which node has the VIP: `platform-ctl.sh status` as a separate command on the whole cluster; that
   node says `(actief)`.
2. **Move the VIP**: on that node `systemctl stop keepalived`. With `BindsTo=keepalived` `cf-platform`
   stops there along with it; another node takes over the VIP and starts the platform. If that node
   also has the database VIP, it moves along: do the test at a quiet moment.
3. **Check**, after a few minutes:
   - one platform runs: `systemctl is-active cf-platform` as a separate command on the whole cluster
     gives `active` once;
   - the platform opens in the browser, and search finds a word from a document's content;
   - `/fotos/personen` shows the faces, and `/beheer` says "key missing" nowhere;
   - `sleutels-check` on the new node with the VIP gives 0, and the sync is green after a minute.
4. **Back**: `systemctl start keepalived` on the first node. The VIP stays on the new node
   (`nopreempt`); still one platform runs.

## Rolling back

After a Platform bijwerken that turned out badly. Platform terug makes the previous image
`cf-platform:local` again on every node. The new one is then called `cf-platform:teruggezet`. The node
with the VIP restarts the platform.

1. **Commands** → **Platform terug** → run on the whole cluster. Leave `MET_DATABASE=nee` at the top
   (that is how it is in the script).
   - If the previous image still knows the database (the new version had no new migration), only the
     image goes back. Nothing is lost.
   - If the previous image does not know the database, it stops on the first node with "NIETS GEDAAN:
     het vorige image start niet op deze database" (nothing done: the previous image does not start on
     this database) and says what would happen. Then nothing has changed on any node.
2. Only in that second case: open Platform terug, set `MET_DATABASE=downgrade` at the top (from 0.8.2,
   try first) or `MET_DATABASE=ja` (see below), **Save** and run it again on the whole cluster. Then set
   it back to `nee` right away and **Save**.
3. At the end Platform terug prints the commit of the previous image. Put it in ClusterForge under
   **Version** and **Apply**. Otherwise the next Platform bijwerken builds the new version again.

What `MET_DATABASE=downgrade` does (from 0.8.2): the **new** image rolls the schema back with
`python -m app.cli db-downgrade <revision of the previous image> --ja`, in a container of its own
(`docker run --rm --network host --env-file /etc/clusterforge/platform.env`). No rows are lost: what
was written after the update stays. Only what the newer revisions added goes. From 0.8.2 to 0.8.1 that
is two things: the search index of 0014 (0.8.1 searches PostgreSQL with LIKE again, by name only) and
the photo places of 0013 (the country and the spot on the map stay). `db-downgrade` names them both.
With a new update to 0.8.2 they come back: the app rebuilds the index and looks up the places again.
Otherwise it goes like `ja`: first wait until every other node has the previous image, marker aside,
stop, a dump as `voor-terug.dump`, then the downgrade, read the revision, the previous image back and
start. If the downgrade fails, the database is unchanged (one transaction), the marker comes back and
the new image runs again; the output then names `MET_DATABASE=ja` as the next step. Details in
`/var/lib/cf-platform/bijwerken/terug.log`.

What `MET_DATABASE=ja` does on the node with the VIP:

1. It checks that `voor-update.dump` is exactly at the previous image's revision, and that every other
   node already has the previous image. If not, it does nothing (see
   [Two runs](#two-runs-nog-niet-and-nog-niet-klaar)).
2. It moves the marker `/srv/platform-data/.cf-platform-active` aside, so no node starts the platform,
   and stops `cf-platform`.
3. It first makes a dump of the database as it is now: `/var/lib/cf-platform/bijwerken/voor-terug.dump`.
4. It restores `voor-update.dump` into the same database, in one transaction: all or nothing.
5. It checks the revision, puts the previous image back, puts the marker back and starts.

What you lose with `MET_DATABASE=ja`: everything that entered the database since Platform bijwerken.
Files uploaded since are still in `/srv/platform-data`, but the app no longer knows them. What was
deleted since is missing. The state from just before the rollback stays in `voor-terug.dump` on that
node.

If restoring the database fails, Platform terug then reads the database's revision:

- **Still the revision from before the restore**: the database has not changed (one transaction). The
  marker comes back and the new image runs again. The same on **Cancel** in ClusterForge or the time
  limit before the database was back.
- **Already the previous image's revision**, or **unreadable**: the marker stays aside and the platform
  stays off. The new image would otherwise migrate the database forward again, and what entered the
  database since the update would be gone anyway. That also applies if it goes wrong afterwards, for
  example when swapping the image or on Cancel. The output says which of the two it is. Then run
  **Platform terug once more** (with `MET_DATABASE=ja` if the output says so). It sees the marker aside,
  looks at the database and finishes it. Platform bijwerken refuses as long as the marker is aside.

The cause is in the output, the details in `/var/lib/cf-platform/bijwerken/terug.log`. That file can
contain data from the database: do not share it lightly.

If Platform terug fails on the node with the VIP after the other nodes are already back, the output
says so. The platform then still runs the new version. Run Platform bijwerken to bring the nodes in
line again: it recognises a rolled-back image and builds the Version again. The same if a node the VIP
node was waiting for refuses (see below).

## Two runs: NOG NIET and NOG NIET KLAAR

This only happens when a node other than the one with the platform's VIP has a VIP (usually the
database's). ClusterForge then runs that node after the node with the platform's VIP. Platform
bijwerken, or Platform terug with `MET_DATABASE=ja`, then goes like this:

1. The node with the platform's VIP says `NOG NIET: ...` (not yet) with the nodes it waits for. It
   changes nothing: no build, no dump, no restart, no database rollback. For ClusterForge it
   succeeded, so the run goes on.
2. The last node it was waiting for builds (or puts the image back) and then stops with
   `NOG NIET KLAAR: ... draai Platform bijwerken nog een keer` (not done yet: run it once more) (or
   `Platform terug`). For ClusterForge the run then failed.
3. Run the same command once more on the whole cluster. Now every other node has the Version (or the
   previous image), and the node with the platform's VIP finishes it.

If the node with the platform's VIP says `NOG NIET` and no `NOG NIET KLAAR` comes in the same run, a
node reported something other than expected. The lines `<node> meldde: ...` in the output say what.
Usually the new Version is not on every node yet (see the message at Apply under
[Updating](#updating)). Nothing has changed then.

If a node refuses in the first run, the database has not been touched yet. Fix the cause and run again.
With Platform terug other nodes may already have the previous image; the message says to run Platform
bijwerken to bring them in line again.

### Last safety net: the ClusterForge dump

Not tested end to end. **Databases** → **Dumps** → the dump from "Beforehand" → **Restore**.
ClusterForge always restores it into a new database `<name>_herstel_<date>`. Then set **Database of
the platform** in the Specification to that name, **Apply**, and run Platform terug. The old database
stays.

## When a command refuses

A refusal or error starts with `GEWEIGERD/FOUT:` (refused/error). The following nodes then do not run.
A refusal in the checks (the first seven rows below) changes nothing on that node. If Platform terug
only refuses on the node with the VIP, the other nodes may already be back; the message then says how
to bring them in line again.

| Message (short) | What it means | What you do |
|---|---|---|
| `... is niet gemount` | `/srv/platform-data` is not mounted on that node | fix the mount first (`journalctl -u cf-platform-mount`) |
| `cf-platform draait op deze node zonder het VIP` | the platform runs where it does not belong | `systemctl stop cf-platform` on that node, then again |
| `het platform draait op 2 nodes tegelijk` | two platforms on the same data and database | stop it on the node without VIP, then again |
| `pg_dump ontbreekt` | no backup possible, so no restart | `postgresql-client` needed (see "Beforehand") |
| `loopt al op deze node` | another command is still busy | wait until it is done |
| `.cf-platform-active.terug bestaat` (Platform bijwerken) | an earlier Platform terug was not finished; the platform is off | run Platform terug once more; that finishes it |
| `cf-platform:vorige ontbreekt` | no previous image (removed, or never updated) | if the new version had no migration: the previous commit as Version and Platform bijwerken; otherwise the last safety net |
| `geen back-up van vóór de update` | `voor-update.dump` is not on this node | see [Known limits](#known-limits) |
| `bouwen mislukt` | `docker build` failed; the platform was not touched | cause in the output, fix, again |
| `database terugzetten mislukt`, `afgebroken`, with `markering teruggezet` | Platform terug with `MET_DATABASE=ja` stopped before the database was back; the database is unchanged and the new image runs again | cause in the output and `terug.log`, then Platform bijwerken or Platform terug again |
| `db-downgrade mislukt` | Platform terug with `MET_DATABASE=downgrade`: the new image could not roll back the schema; the database is unchanged and the new image runs again | the last lines in `terug.log`, then Platform terug with `MET_DATABASE=ja` |
| `MET_DATABASE=…: kies nee, ja of downgrade` | a typo at the top of the command | correct the value, **Save** |
| `De database is al teruggezet` or `is niet te lezen` | Platform terug stopped when the database was (maybe) already back; the platform is off | Platform terug once more (see [Rolling back](#rolling-back)) |
| `de app antwoordt niet` | the new version does not start | Platform terug |
| `... schrijven mislukt` (`.cf-platform-bijwerken`) | the node cannot write its report in `/srv/platform-data` | check the mount, then again |

`NOG NIET` and `NOG NIET KLAAR` are not errors: see [Two runs](#two-runs-nog-niet-and-nog-niet-klaar).

## What you never do

- **`install.sh` on a cluster node** (`curl … install.sh | bash` or `sudo bash install.sh`). That puts a
  one-node platform next to it, with its own database and compose, separate from the cluster.
  `install.sh` is only for [infra/single](../../infra/single/README.md).
- **Only the Specification** (change Version and Apply) and thinking the platform is updated. Nothing is
  built or restarted. And if ClusterForge does reapply everything (the message under "Updating"), then
  without `cf-platform:vorige` and without a dump for Platform terug.
- **Updates with "Docker Compose (pull; on a new image down and up -d)"** for the platform. The image
  `cf-platform:local` is in no registry. An `up -d` outside `cf-platform` also starts the platform on a
  node without VIP: two platforms on the same data and database.
- **Pruning images** on a platform node (see "Beforehand"): it erases `cf-platform:vorige`.
- **0.8.2 with Gezichten en zoeken op beeld on, without PR #163.** ClusterForge `main` then already sets
  `PLATFORM_ANALYSE_POSTGRES` (since `26879dd`), but the key sync does not delete: after "off" a key
  stays on the other nodes. Do not switch the variable on yourself either.

## Known limits

- **`voor-update.dump` is only on the node that had the VIP during the update.** If the VIP has moved
  since, Platform terug with `MET_DATABASE=ja` refuses. Then copy that file to
  `/var/lib/cf-platform/bijwerken/` on the node that has the VIP now, or set `DUMP=` at the top to
  another dump from before the update (made with `pg_dump -Fc`). The script checks that dump's revision
  and refuses a wrong one.
- **Platform terug on the node with the VIP reads the database with `psql`**, also with
  `MET_DATABASE=nee`. Without `psql` it refuses there.
- **Updates and Maintenance** move the VIP by stopping keepalived, but that does not stop
  `cf-platform`. The platform can then briefly run on two nodes. Not tested on real nodes. Both
  commands refuse in that case. The planned template change for 0.8.2 (`BindsTo=keepalived`) should
  solve this.
- **The check for two platforms** asks the other nodes over HTTP on port 80. If a firewall is in
  between, the check only sees its own node.
- With `MET_DATABASE=ja` the nodes without VIP go back first. If the node with the VIP drops out before
  its turn, another node starts the old image on the new database. That does not start; the VIP jumps
  on. Then run Platform bijwerken.
- An image from before the first Platform bijwerken has no known commit yet; the script then takes the
  commit from `/var/lib/clusterforge/platform-image.rev`.
- **The 0.8.2 search index needs a database with a UTF-8 ctype**, as ClusterForge creates it
  (`C.UTF-8`). With `LC_CTYPE` `C` PostgreSQL only knows ASCII letters: a word with an accent, Greek or
  Cyrillic then cannot be found. The app says so in the log at start ("de database heeft LC_CTYPE C").
  Check with `SELECT datctype FROM pg_database WHERE datname = current_database();`.
- **A phrase in a long text on PostgreSQL.** A tsvector knows at most position 16,383, and at most 256
  positions per word. After about 16,000 words, or after the 256th occurrence of a word, a phrase
  ("…") sometimes does not find what SQLite finds there, or finds something that is not there like
  that. Single words are found by the index up to the 1 MB limit. A phrase never spans two columns
  (name, title, text, OCR, meta), as on SQLite.
- **A database that ran an earlier 0014** (a test cluster on the branch before the review of PR #6)
  keeps the old functions and misses the `capped` column: a migration does not run twice. Roll it back
  first with `python -m app.cli db-downgrade 0013 --ja` (with the current image) and start again: the
  app then runs 0014 again and builds the index.

## Background work on one node

Every node runs the same app, so also the same background loops. Work with a job queue (previews,
indexing, media) takes one node per job. For the loops without a queue a PostgreSQL advisory lock keeps
it on one node at a time (`app/singleton.py`, BACKLOG item 45):

- refreshing calendar subscriptions (every quarter of an hour, `agenda-abonnementen`);
- appointment reminders (every minute, `agenda-herinneringen`);
- media management (searching, importing downloads, subtitles; every minute, `mediabeheer`).

Whoever does not get the lock skips that round. If the node with the lock drops out, PostgreSQL closes
its connection and another node takes the next round. Who is busy now:
`SELECT pid, objid FROM pg_locks WHERE locktype = 'advisory';` on the primary. Still on every node:
fetching the client apps (`data/apps`) and cleaning up interrupted uploads; they do no double work that
can do harm. The holder checks every 15 seconds that it still has the lock; after a failover of the
database it stops its round instead of running next to the new holder.

## Database connections and limits

Each node opens at most 15 connections (`PLATFORM_DB_POOL_SIZE=5` plus `PLATFORM_DB_POOL_OVERFLOW=10`).
Before raising them, check that nodes × (size + overflow) stays under `max_connections`. A statement
stops after 120 seconds (`PLATFORM_DB_COMMAND_TIMEOUT`, `0` turns all limits off) and a wait for a lock
after 30; migrations and `app.cli` have no limits. The app only connects to a primary. If the primary
becomes a replica, `/health/ready` reports it and the app reconnects.

Content is stored once, so one node can be cleaning up a file while another receives the same one. Both
take a PostgreSQL advisory lock on that content (`app/bloblock.py`): the upload waits for the clean-up and
then stores its own copy, and the clean-up skips content that is being added.

A resumable upload may continue on another node. Whoever is busy with it holds a lease in its row
(`app/uploadlease.py`), renewed every 15 seconds. If that node drops out, another one can continue after
at most a minute; until then the client hears `upload_busy` and tries again by itself.

## Live updates on every node

Every event (a new file, a finished preview, a new share) goes with `pg_notify` on the channel
`platform_live` to every node and every process (`app/livebridge.py`); every node listens on its
own connection (`LISTEN`). That way someone connected through another node also sees it live, and
the folder ETags of WebDAV stay correct on every node. No Redis needed.

- **Too large** (more than about 8 KB, e.g. a big bulk action): on the other nodes the
  connections of those users drop; the app reconnects and reloads everything.
- **Database failover**: the nodes reconnect (waiting up to 30 s); after that every open
  connection reloads once. In the log: `Luisteren naar de andere nodes onderbroken` and
  `Weer verbonden met de andere nodes`.
- **Checking** on the primary: `SELECT pid, client_addr, query FROM pg_stat_activity WHERE
  application_name = 'platform-live';` shows two connections per app process: one that listens
  and one that sends.
- **Off**: `PLATFORM_LIVE_CLUSTER=false` (then again only within the process, as before this
  version).

## What is on a node

| What | Where | By whom |
|---|---|---|
| the image that runs or starts on failover | `cf-platform:local` | ClusterForge and Platform bijwerken |
| the image from before the last update | `cf-platform:vorige` | Platform bijwerken |
| the image Platform terug came from | `cf-platform:teruggezet` | Platform terug |
| which commit belongs to which image | `/var/lib/cf-platform/bijwerken/gebouwd`, `vorige.rev` | Platform bijwerken |
| the dump from before the update (VIP node only) | `/var/lib/cf-platform/bijwerken/voor-update.dump` and `voor-update.info` | Platform bijwerken |
| the dump from before the rollback | `/var/lib/cf-platform/bijwerken/voor-terug.dump` | Platform terug |
| the 5 newest dumps | `/var/backups/cf-platform` | the template's `platform-ctl.sh` |
| the face keys, per owner (secret, never in a dump) | `/var/lib/cf-platform/sleutels/gezichten` | the app on the node with the VIP; the `platform-sleutels` sync on the others |
| which version each node has, and which nodes the VIP node waits for (shared, no secrets) | `/srv/platform-data/.cf-platform-bijwerken/node-<name>`, `wacht-bijwerken`, `wacht-terug` | Platform bijwerken and Platform terug |
