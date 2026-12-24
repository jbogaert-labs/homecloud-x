# Runbook: search and photos

Version 0.8.0 searches the content of documents, also of scans with OCR, adds place names and
countries to photos, finds duplicates and knows people. Searching by name lives in the database
itself (triggers) and works right away. The rest happens in the background: the content of
documents, the text of scans, the place, camera and hash of photos. What 0.8.0 is and how to
update is in `infra/single/README.md` ("Updating to 0.8.0 (search and photos)").
Version 0.8.1 adds faces and image search ("Updating to 0.8.1 (faces and image search)"
in the same README); those have their own runbooks: [analyse.md](analyse.md) and
[gezichten.md](gezichten.md).
This runbook covers what the script does, the safety copy, place names, reading the status, the
weekly check, rebuilding the index, measuring search, measuring search next to media and office,
back to 0.8.1 from `ae163ac`, back to 0.8.0 from `59e0250` and back to 0.7.1.

Everything below happens in the Console of the container (the LXC), as root. `dc` is the function
from the README (Handy commands): `docker compose` with exactly the files of the install
script. The data lives in `DATA_ROOT` from `/opt/platform/.env`: `/tank/platform`, or without a
mount point `/tank`, `/opt/platform/data/platform`. In the app that folder is called `/data`. The
commands below use `$DATA_ROOT`; set it in the Console first:

```bash
DATA_ROOT=$(sed -n 's/^DATA_ROOT=//p' /opt/platform/.env) && echo "$DATA_ROOT"
```

The install script, as long as 0.8.0 and 0.8.1 are not on `main`, is on the branch:

```bash
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/claude/stappenplan-uitwerken-lu4uv3/infra/single/install.sh | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 bash
```

Below this is simply "the script"; you put a setting before `bash`, like
`… | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 PLAATSEN=uit bash`.

## What the script does for search on every run

1. It reads `PLAATSEN` from the environment before `/opt/platform/.env`. Only `aan` or `uit`;
   anything else stops the script right away, before anything changes. If `.env` holds anything
   other than `aan` or `uit`, it stops too, asking you to set it right.
2. If `PLAATSEN` is missing from `.env`, `PLAATSEN=aan` is added. An existing value stays, unless
   you pass one yourself.
3. **Place names.** With `aan` it fetches the two sources into `$DATA_ROOT/geo`, if they are not
   there (correctly) yet. Each file first goes to `<name>.part`, and only moves into place when it
   has exactly the right number of bytes and the sha256 matches (mode 640, owned by uid 10001). If
   it fails, the script says `Plaatsnamen: niet geladen` and carries on: this never stops the
   script.
4. Office has open documents saved, as always.
5. **The safety copy** of the database, while the old app is still running (below). If it fails,
   the script stops here, before anything changes to the app.
6. It replaces the app and waits until `/health` answers. On the first start of 0.8.0 migration
   0010 runs (seconds). Updating from 0.7.1 to this branch, the app uses more memory once at that
   start: filling 0010 keeps its temporary rows in memory, never in a file next to the database
   (±120 MB at 100,000 files, ±770 MB at 300,000). At start the app builds `geo/places.sqlite`
   from the sources (±1 minute). If the app was not restarted in this run (same image, same
   settings) but the sources are new, the script builds it in the running app
   (`app.cli geo-load`).
7. Then media and office, as always.
8. The final text says `Zoeken op naam werkt meteen. De inhoud wordt nu op de achtergrond gelezen;
   volg het op /beheer → Zoeken en foto's.`, the state of the place names (with the command for
   on, off or trying again) and where this run's safety copy is.

## The safety copy

Before every update the script makes a copy of the database:
`$DATA_ROOT/backup/platform-<schema version>-<time>.db`, for example
`platform-0009-20261109T201502.123Z.db` (the time in UTC). The schema version is the alembic head
of the database at that moment: `0009` for 0.7.1, `0010` for 0.8.0 up to `59e0250`, and `0012`
for the branch after that and for 0.8.1 (with the tables for faces and image search; see "Back to
0.8.0 from `59e0250`").

- **How.** With `sqlite3.Connection.backup`, while the app runs: the copy is consistent, even if
  someone is saving at that moment. The script runs `api/app/backup.py` of the new code for that,
  with the image that is there now and only the Python standard library. That way it also works
  with the 0.7.1 image, which does not have `app.cli db-backup` yet.
- **Without faces and without images.** The copy first goes to a `.part`. In it the rows of
  `face_person`, `face`, `face_scan`, `face_owner` and `blob_embed` are removed (where those tables
  exist), with `secure_delete`, so the free pages are empty too. Only then does it get its real
  name. After restoring, the app computes them again. Otherwise the whole database is in it, with
  accounts, shares and the 2FA secrets: hence mode 600 (the folder 700), owned by the app user,
  and never in a log. Protect a copy you put somewhere else as well as the `.env`.
- **Which ones stay.** Per schema version the newest. A second run on the branch therefore
  replaces the previous copy of `0014`, but the last copy of `0009` (from before the migration)
  and those of `0010`, `0012` and `0013` always stay. Files in the folder with other names are left
  alone. Space: per copy the size of `platform.db`, and there are at most five (`0009`, `0010`,
  `0012`, `0013` and `0014`; `0013` only if you ran the branch while it was there). That `0009`
  copy is from the day of the update: whatever changed after that is not in it. A fresh 0.8.0
  install has none. "Back to 0.8.0" and "Back to 0.7.1" (below) therefore first make a fresh copy
  of the current head.
- **Failed.** Then there is no copy (no `.part` either), the message is above the line "De
  reservekopie van de database lukte niet", and the script stops. The app keeps running as it did.
  For example a full disk (`df -h "$DATA_ROOT"`), or something else in the place of the `backup`
  folder. Fix it and run the script again.
- **First install** (no database yet): no copy.

A copy by hand, with the app of 0.8.0 or later (same text, same rules):

```bash
dc exec -T platform python -m app.cli db-backup
ls -l "$DATA_ROOT/backup"
```

This is a safety net for the update, not a backup: the copy is on the same disk. The backup stays
the ZFS snapshot of `/tank/platform` (README, "Backup"; without `/tank` there is none).

**Restoring a copy.** Only if the database itself is broken, or `db-downgrade` (below) fails.
Whatever changed after the copy is not in it: new folders, uploads, shares and changes since that
run are then gone from the database (the files of new uploads stay on disk as loose blobs). Keep
the current database next to it; the `-wal` and `-shm` go along too, otherwise SQLite reads them
into the copy:

```bash
dc stop platform media
cd "$DATA_ROOT"
ls -l backup/
mkdir -m 700 database-voor-terugzetten
for f in platform.db platform.db-wal platform.db-shm; do [ ! -e "$f" ] || mv "$f" database-voor-terugzetten/; done
install -m 600 -o 10001 -g 10001 backup/platform-0009-<tijd>.db platform.db
```

With `install`, pick the copy you want (the time is in the name). Then run the script of the
version that belongs to the copy. For a copy of `0009` that is the 0.7.1 script: the first three
lines and the last of "Back to 0.7.1" (below); skip `dc stop`, the copy and the downgrade, because
the app is already stopped and the copy is already at 0009. For any later copy it is the normal
script; it migrates the copy forward again at start.
The app then computes faces and images again; the search index is simply in the copy.

## Place names

The country comes from the Natural Earth 10m borders (public domain), the place from GeoNames
cities1000 (CC BY 4.0; the attribution is under the map on `/fotos/kaart`, from
`/geo/attribution`, in the README under Bronnen, and since 0.8.1 on `/over`, via Account → Bronnen
en licenties): the nearest place within 30 km, in the same country. Everything happens in the
container, without looking anything up online. The sources (±16 MB) are in `$DATA_ROOT/geo`,
together with the table the app builds from them (`places.sqlite`).

- **On or off.** `PLAATSEN=aan` (default) or `PLAATSEN=uit` in `/opt/platform/.env`. Change it with
  the script: `… | PLATFORM_BRANCH=… PLAATSEN=uit bash`, and back on with `PLAATSEN=aan`. With
  `uit` the script fetches nothing and the app loads no place names; the rest of search and photos
  works normally, and the map then only has the places from GPS.
- **Not loaded.** If fetching failed (no internet, GitHub or PyPI unreachable, a sha256 that does
  not match), the platform works without place names. Run the script again later: it only fetches
  what is not right yet. What went wrong is in the script output (`Kon <bestand> niet ophalen, of
  de sha256 klopt niet (<adres>).`).
- **Loading by hand**, for example if the final text said `Let op: plaatsnamen laden lukte niet`:

  ```bash
  dc exec -T platform python -m app.cli geo-load
  dc exec -T platform python -m app.cli geo-load --force
  ```

  Without `--force` it does nothing if `places.sqlite` is already correct; with `--force` it
  rebuilds it. Exit code 1 if a source is missing or wrong.
- **The places again.** After every new build of `places.sqlite` (by the app at start, or with
  `geo-load`), photos with a GPS location but no place and country yet get them automatically: in
  the background, once per build. If you switch `PLAATSEN` from `uit` back to `aan`, the next
  start does that too. That does require the start with `uit` to have cleared its note of the
  previous build. If the log of that start says `Plaatsnamen: Setting geo.places niet gewist`, the
  photos read with `uit` only get a place after **Plek, camera en datum opnieuw lezen**. At sea the
  place stays empty. A photo that already had a place keeps it until it is read again. Everything
  again: `/beheer` → Zoeken en foto's → **Plek, camera en datum opnieuw lezen** (below).

## Reading the status

On `/beheer` → **Zoeken en foto's** (Alt+9; admins only) you see, top to bottom, refreshed every
5 seconds:

- **Zoekmachine**: `FTS5 (snel)` (the SQLite index) or `LIKE (langzamer)` (the fallback, without
  ranking: during a rebuild, or if this SQLite has no FTS5). Below it **Tekst uit documenten
  lezen**: `in de zandbak van de mediaworker` or `buiten de zandbak (zonder mediaworker)`;
- **Achtergrondwerk** (background work): `loopt` or `gepauzeerd`, with the button
  **Achtergrondwerk pauzeren** (or **Achtergrondwerk hervatten**);
- **Index**: **Namen** `klaar` (or `worden opnieuw opgebouwd`), **Tekst uit bestanden** `n van m
  bestanden` with a bar, **Mislukt** `n inhouden` and **Controle (wekelijks)** (see "The weekly
  check" below); the button **Index herbouwen**;
- **Herbouwen**, only while one runs: what (`De index`, `Plek, camera en datum`, `Duplicaten`),
  how far, since when, with a bar;
- **Mislukte inhouden** (failed content): `Niets mislukt.`, or the buttons **Mislukte opnieuw**
  and **Lijst van mislukte tonen**. The list gives per content the sha256, the step, a code and
  when; never a name, because one content can belong to several files;
- **Foto's: plek en duplicaten**: the buttons **Duplicaten opnieuw berekenen** and **Plek, camera
  en datum opnieuw lezen**;
- **Het afgelopen uur** (the last hour): how often a search query hit its time limit (rounds B and
  C), and how often search was too busy;
- **OCR** (installed, on, pages in the queue), **Plaatsnamen** (loaded, the source, the date) and
  **Zoekbench** (the latest measurement, below).

How long the background takes (estimated for one core; the measurement below tells what your CPU
does):

| What | For 100,000 files (20,000 documents, 55,000 photos) |
|---|---|
| text from documents | ±10–15 minutes |
| updating the index | ±30 seconds |
| GPS, camera and hash of photos | ±2.5–5 minutes |
| country and place | ±1 minute |

OCR is not in the table: it depends on how many scanned pages you have. OCR reads scanned PDFs
automatically, after the text (at most 200 pages per document); photos only on request or with
"Tekst in foto's herkennen". A full landscape scan (rotated 90°) does ±6.0–6.6 pages per minute on
one core: a stack of only such scans costs ±160 minutes per 1,000 pages, full upright scans ±60.
Too long: switch OCR off on the same tab (**OCR uitzetten**); the queue then stays until you switch
it back on.

The background work gives way to media and office: if 2 or more video conversions run, or
OnlyOffice starts, it waits a while. Searching by name never waits.

Reading photo data (photometa: the date, the place, the hash for duplicates) does not wait. It
runs at `nice` 19, but `nice` only weighs within one container. Video conversions run in the media
worker, another container, so photometa does not give way to them. If you re-read many photos
while someone watches a film, that film may stutter briefly after seeking.

Uploads and saves go before the background work. The app writes one thing at a time to the
database (SQLite has one write lock) and queues the writers: requests first, background work after
(`app/dbgate.py`). An upload therefore waits at most for the background write already in progress.
That stays within 1 s on a disk where an `fsync` (committing to disk) costs up to ±0.2 s extra; at
±0.3 s, or if another process writes gigabytes to the same disk, no longer. With many uploads on a
slow disk the background work slows down, because requests go first. `synchronous=NORMAL` in
SQLite would remove that `fsync`, but then a saved change can be lost after a power failure; that
choice has not been made.

From the console:

```bash
dc exec -T platform python -m app.cli search-check
dc exec -T platform python -m app.cli search-check --volledig
```

`search-check` compares 1,000 random files in the index with the source; `--n` picks another
number, and an `--n` above the number of files compares them all. It names the first 50
differences (with the node number, no name) and counts the rest; exit code 1 on a difference.
`--volledig` also runs the FTS5 integrity check, which reads the whole index; the number of
compared files stays that of `--n`. If a rebuild is running, it says so and you wait until it is
done.

## The weekly check

The app checks by itself whether the index still matches the source. Once a week it compares 200
random files in the index with what the database has, like `search-check` above, but with fewer
files. It only reads, in one snapshot, and does not hold up the app's writes: whoever uploads or
saves something notices nothing.

- **When.** Every hour the app checks whether it is time. With no result yet, right away: so the
  first time shortly after the first start of 0.8.0. After that, a week after the previous result.
  That time is in the database, so a restart does not restart the week.
- **No result: try again next hour.** If the background work is paused (**Achtergrondwerk
  pauzeren**), an index rebuild is running, or there are no files yet, it skips its turn and tries
  an hour later. The previous result then stays.
- **Only with FTS5.** If the app searches with LIKE because there is no index (this SQLite has no
  FTS5, `PLATFORM_SEARCH_INDEX=uit`, or PostgreSQL), there is nothing to compare and it does not
  run.
- **Where you see it.** On `/beheer` → Zoeken en foto's, under Index, the line **Controle
  (wekelijks)**: `nog niet gedaan`, `<tijd>: 200 bestanden vergeleken, geen verschil`, or in
  orange, as a warning, `<tijd>: 3 verschillen met de bron (200 vergeleken)`. Each file with a
  difference counts once. With LIKE it says `loopt alleen met FTS5`. The app log only says how many
  files it compared and how many differences it found, never a name or text.

**On a difference.** Below the orange line `/beheer` says what to do:

1. Rebuild the index: the button **Index herbouwen** (see "Rebuilding the index" below). If you
   first want to know which files they are, run `search-check --n <more than the number of
   files>` (above). The weekly check only keeps counts, and `search-check` draws its own sample;
   with such an `--n` it compares all files (that reads everything and takes a while with many
   files). It names the first 50 differences.
2. Wait until the rebuild is done. After a difference the app does not wait a week, but checks
   again every hour. Within an hour after the rebuild it says `geen verschil`, or the difference
   comes back.
3. If the difference comes back after the rebuild, the search triggers themselves are broken.
   Restore them with `search-triggers` (under "Rebuilding the index"); that also rebuilds the index
   afterwards.
4. If it still comes back after that, something in the app itself is wrong. Keep the output of
   `search-check` (only the file numbers, no names) for whoever investigates.

The check never repairs anything itself: that stays manual.

## Rebuilding the index

Needed after a difference in the weekly check or from `search-check`, or if search does not find
something that is there. Rebuilding happens in chunks while the app runs. Until the new index is
ready, everyone searches with LIKE: that works, only slower and without ranking. On `/beheer` →
Zoeken en foto's:

- **Index herbouwen** (under Index): names and text back into the index, from what the database
  already has. Documents are not read again. It first asks `De index herbouwen?`; **Herbouwen**
  starts, **Annuleren** (or Esc) does not. While it runs the button is gone and the progress is
  under Index. At 100,000 files it takes a few minutes;
- **Plek, camera en datum opnieuw lezen** (under Foto's): for all photos and videos again (after
  new sources);
- **Duplicaten opnieuw berekenen**: a new pHash for all photos; until a photo has its new one, the
  old one stays.

Those two also ask first (**Starten** or **Annuleren**). At most one index rebuild runs at a time,
and one for photos.

Or from the console, the same index rebuild:

```bash
dc exec -T platform python -m app.cli search-rebuild
```

It reports per chunk how far it is (`tot num … van …`), and at the end how long the longest chunk
took. If the search triggers themselves are broken (a difference from the weekly check or from
`search-check` that comes back after a rebuild), `search-triggers` restores them and rebuilds
afterwards:

```bash
dc exec -T platform python -m app.cli search-triggers
```

**Mislukte opnieuw** puts everything that failed back in the queue (a document or photo that could
not be read). Whatever fails again goes back on the list; often the file itself is broken or
encrypted. **Achtergrondwerk pauzeren** stops the reading (the index and OCR, and also an index
rebuild, between two chunks); search keeps working. Don't forget to press **Achtergrondwerk
hervatten**: the pause stays, even after a restart. Resuming sets the index and OCR reading again
right away.

## Measuring search

The measurement builds a tree of 100,000 files in a temporary folder under `/data/cache`
(`$DATA_ROOT/cache`), measures search for "eigenaar" (one person) and "alles" (30 people), and
cleans that folder up again, also on an error or Ctrl-C. Nothing changes to the app or your files.
It takes a few minutes and briefly needs ±1.1 GB free (plus 512 MB reserve; with less it does not
start). Do it at a quiet moment: it is CPU heavy.

```bash
dc exec -T platform python -m app.cli bench --los
```

The output is a table per scope: p50, p95 and max in ms, and how often a faster round was needed.
The design target is a p95 under 200 ms. The short part goes to `/data/cache/zoekbench.json` (only
times, counts and the SQLite and Python versions), and `/beheer` → Zoeken en foto's →
**Zoekbench** shows the p95 of "eigenaar" and "alles", with the time of the measurement. Exit code
1: the bench is missing, there is too little space, or it failed (the previous result then stays).
Exit code 3: this SQLite has no FTS5; the app then searches with LIKE.

## Measuring search next to media and office

`e2e/perf/zoek_samen.py` measures whether search, the app and the background work get along with
the media load test and, if you want, editors in OnlyOffice. It does not run in the app container,
but in a checkout of the repository with `uv` and `ffmpeg` (the sandbox, or your own machine), with
its own servers in a temporary folder. Your files are not involved.

Three steps, each while the load test runs (`app.cli media-loadtest`):

1. **pauze**: a queue of documents to read, but the background work paused. The baseline.
2. **achtergrond**: the pause is lifted as soon as media runs, and photometa re-reads all photos
   (the hash rebuild). The index then gives way (Defer, default at 2 conversions); the target is
   that it reads again within 90 s after the load test.
3. **zonder_defer**: new documents, and Defer off (`PLATFORM_INDEX_DEFER_TRANSCODES=1000`). A
   report: what happens if only `nice` and the idle IO class protect.

The full load: per step 5,000 documents, and once 5,000 photos (640 × 480 with EXIF, 85% with a
location, each with its preview; in the folder "Foto's") and 500 scanned PDFs for OCR (in the
folder "Scans"). The photos are marked as already read, so photometa only starts working at the
rebuild of steps 2 and 3.

During each step: 2 search queries per second, `GET /files/root?limit=200` (the first page, as the
web app opens a folder) and `/health` every second, the machine's `MemAvailable`, how far text,
ocr and photometa are, and whether the app and the worker are still the same processes. The
targets (step 2): every media start ≤ 5 s and 0 stalls, search p95 ≤ 200 ms,
`/files/root?limit=200` p95 ≤ 200 ms, `/health` p95 ≤ 50 ms (each without a single failed
request), `MemAvailable` ≥ 1.5 GiB, no container `OOMKilled` (DS, with a memory limit), the app and
the worker still alive, the index reading again within 90 s, and with OnlyOffice saving ≤ 1.2 × the
baseline and 0 lost words (only if the editors ran fully in both steps next to the load test). Each
target says `gehaald`, `niet gehaald` or `niet te meten`. At the end there is a `=== kort ===`
block.

Needed, besides `uv` and `ffmpeg`: a built web app (`cd web && npm run build`), and for the scans
`tesseract` with `nld`, `eng` and `osd` and the DejaVu Sans font (`fonts-dejavu-core`). With
`--kort` the script skips the scans without them and says so (`niet in deze meting`); without
`--kort` it stops right away with the reason.

**Short** (like the job `e2e-media-perf` in CI, as a report: 60 s per phase, 1 media session, 300
documents per step, 300 photos and, with `tesseract`, 20 scans; without OnlyOffice; ±5 minutes):

```bash
cd api
uv run python ../e2e/perf/zoek_samen.py --kort --json /tmp/zoek-samen.json
```

**Full, with OnlyOffice** (300 s per phase, 3 sessions, 5,000 documents per step, 5,000 photos,
500 scans, 5 editors; ±40 minutes, plus creating the photos and scans). This uses the real DS of
the office measurements (`e2e/office_ds.sh`) and Chromium for the editors. DS must have a memory
limit, otherwise `OOMKilled` means nothing and the script stops: `office_ds.sh` only sets
`--memory 2g` if `docker info --format '{{.MemoryLimit}} {{.CPUCfsQuota}}'` says `true true`
(otherwise start DS by hand with `--memory 2g --memory-swap 2g`). The script limits the worker to
3 cores itself, as `compose.media-limits.yaml` does on the LXC (`cpus: 3`, one core free for the
app); not the app, DS or the editors. So don't run it under `taskset`: then the app shares the
ffmpeg cores and that ends up under `niet in deze meting`. Run it on a quiet machine with ±8 GB
free:

```bash
export OFFICE_DS_NAME=meet-ds OFFICE_DS_PORT=18150 OFFICE_DS_DIR=/tmp/meet-ds \
  OFFICE_DS_CONFIG=$PWD/infra/single/office/local-production-linux.json
bash e2e/office_ds.sh start && bash e2e/office_ds.sh wait
cd web && npm run build && cd ../api
E2E_REAL_DS=http://127.0.0.1:18150 E2E_REAL_DS_SECRET_FILE=/tmp/meet-ds/jwt.secret \
  uv run --with playwright python ../e2e/perf/zoek_samen.py --office --json /tmp/zoek-samen.json
cd .. && bash e2e/office_ds.sh stop
```

Smaller is possible with `--duur`, `--sessies` and `--bewerkers` (for example `--sessies 2
--bewerkers 3`, the size for 8 GB). With smaller `--docs`, `--fotos` or `--scans` it is no longer
the full load; that is then listed under `niet in deze meting`. Exit code 1 if a step 2 target is
missed or cannot be measured (always 0 with `--kort`). Without `--office` the OnlyOffice and
`OOMKilled` targets cannot be measured, so a full measurement without OnlyOffice always ends on
`niet geslaagd` (exit code 1): the other targets are still listed.

**With the analysis fully on** (0.8.1): `--analyse <folder with models>` and
`--analyse-lock <models.lock>` add a real analysis worker, on one core, with faces and image search
on for the admin of the measurement, and the measurement waits until its photos are in the image
index. The photos are then 1024 × 768, with the 256 and 1024 previews the analysis reads, and
every 5 s one image search query is sent (the words of those queries are never in the report). Two
targets are added: image search p95 ≤ 250 ms, and the sum of the analysis memory (the highest
VmHWM per process kind) ≤ 2.5 GB. In CI `--kort --analyse nep` (a fake worker) only runs as a
report. On the LXC this is not needed: there `beeld-bench` and `analyse-bench` measure the CPU
([analyse.md](analyse.md), [gezichten.md](gezichten.md)).

The app runs from `api/.venv` (without numpy and onnxruntime, as it ships); the analysis worker
comes from `api/.venv-analyse`, which must therefore exist. Never `uv run --extra analyse` without
`UV_PROJECT_ENVIRONMENT=.venv-analyse`: then numpy and onnxruntime end up in `api/.venv`. For
example (with DS as above, and not under `taskset`):

```bash
cd api && UV_PROJECT_ENVIRONMENT=.venv-analyse uv sync --frozen --extra analyse
E2E_REAL_DS=http://127.0.0.1:18150 E2E_REAL_DS_SECRET_FILE=/tmp/meet-ds/jwt.secret \
  uv run --no-sync --with playwright==1.65.2 python ../e2e/perf/zoek_samen.py --office \
  --sessies 2 --bewerkers 3 --duur 300 --docs 5000 --analyse <map met modellen> \
  --analyse-lock <models.lock> --json /tmp/zoek-samen-i2.json
```

**Disk space.** The whole measurement must keep ≥ 10 GiB free on the disk of its temporary folder:
otherwise media refuses every start (`503 media_busy`, reason `disk`; `DISK_MIN`), and the media
target fails. With `--analyse` the measurement used up to 2.6 GiB, so start with ≥ 13 GiB free.

## Back to 0.8.1 from `ae163ac`

If 0.8.2 does not work well, go back here first: everything of 0.8.1 stays, including the faces
and the image index. This also works with the analysis on. These are the commands, in this order,
with the full commit of 0.8.1 (`ae163ac`):

```bash
git -C /opt/platform/src fetch -q origin
git -C /opt/platform/src cat-file -e 'ae163ac69470343de7bc8d876db1a48e7da9331e^{commit}' && echo "ok: 0.8.1 is there"
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/ae163ac69470343de7bc8d876db1a48e7da9331e/infra/single/install.sh -o /root/platform-install-0.8.1.sh && echo "ok: the script is there"
dc stop platform media
dc run --rm --no-deps platform python -m app.cli db-backup
dc run --rm --no-deps platform python -m app.cli db-downgrade 0012
PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 PLATFORM_SRC_REF=ae163ac69470343de7bc8d876db1a48e7da9331e bash < /root/platform-install-0.8.1.sh
```

Per step (as for 0.7.1 below):

1. **Check that 0.8.1 is there, and the script in a file, before you stop anything.** If the
   second and third lines don't both say "ok", stop.
2. **Stop** (`dc stop platform media`). The `analyse` container may keep running: it does not touch
   the database.
3. **A fresh copy** with the current image. It says
   `De reservekopie staat in /data/backup/platform-0084-<tijd>.db (… MB).` If it says anything
   else, stop: no downgrade without this copy.
4. **The schema back to `0012`** with the current image, because only that one knows the newer
   migrations. Whatever came after 0.8.1 is removed (on SQLite some migrations remove nothing).
   `db-downgrade` says (the CLI speaks Dutch):

   > Alle opmerkingen onder mappen en bestanden gaan weg. De mappen en bestanden zelf blijven.
   > Alle passkeys gaan weg. Inloggen gaat daarna weer met wachtwoord (en 2FA); een nieuwere
   > versie vraagt om de passkeys opnieuw toe te voegen.
   > Alle agenda's en adresboeken gaan weg (afspraken, taken en contacten). Exporteer ze eerst in
   > je agenda- of contacten-app als je ze wilt houden.
   > De pagina Torrents gaat leeg: de verzoeken in eigen woorden en de lijst van zelf gekozen
   > downloads. Wat al in een bibliotheek staat, blijft.
   > Live tv gaat weg: de kanalen, de gids en de favorieten. De instellingen (m3u en gids)
   > blijven in de tabel setting staan; een nieuwere versie leest ze opnieuw.
   > Alle sportactiviteiten gaan weg (ook de bewaarde GPX- en TCX-bestanden erin). Download ze
   > eerst als je ze wilt houden; wat in Bestanden staat, blijft.
   > De keuze voor kopieën in het cluster per bibliotheek gaat weg. Staat er inhoud in blobs-r1/,
   > blobs-r2/ of blobs-r3/ (PLATFORM_BLOB_SPLIT), zet dan eerst elke bibliotheek op Standaard en
   > laat een ronde lopen: een oudere versie kijkt daar niet.
   > Het logboek van de account-resets en de openstaande reset-codes gaan weg. Een tijdelijk
   > wachtwoord dat nog niet gewijzigd is, blijft werken als gewoon wachtwoord: reset dat account
   > daarna opnieuw.
   > De gevolgde films en series, de verzoeken en de geschiedenis van de downloads en ondertitels
   > gaan weg. Je bibliotheken en bestanden blijven.

   and asks for "ja". At the end: `De database staat nu op revisie 0012.` If it then says
   `De WAL is niet leeg: …` (exit code 3), run
   `dc run --rm --no-deps platform python -m app.cli db-checkpoint` until it says `De WAL is leeg.`
   If `db-downgrade` says anything else, stop, restore the copy from step 3
   (`backup/platform-0084-<tijd>.db`, see "Restoring a copy" above) and run the normal script of
   the branch.
5. **Install 0.8.1** with the script of `ae163ac`. It first makes one more copy (now of `0012`;
   it replaces the `0012` copy from the update to 0.8.2, and the copy from step 3 stays), builds
   the 0.8.1 image and starts it, with the analysis as it was.

If the downgrade fails, you can also use the `0012` copy that the update to 0.8.2 made
(`backup/platform-0012-<tijd>.db`, see "Restoring a copy" above): whatever entered the database
since that update is then gone. Then the last line of the block above (the 0.8.1 script).

**Forward again.** The script of the branch, without `PLATFORM_SRC_REF` (the same command as in
"Back to 0.7.1" below). The database migrates forward again at start.

## Back to 0.8.0 from `59e0250`

Since 0.8.0 faces and image search were added (migrations 0011 and 0012, and the `analyse`
container; on by default in 0.8.1). If 0.8.1 does not work well, go back here first and not to
0.7.1: search, place names, duplicates, people and smart albums stay. This also works with the
analysis on. These are the commands, in this order, with the full commit of 0.8.0 (`59e0250`, the
last one before faces and image search):

```bash
git -C /opt/platform/src fetch -q origin
git -C /opt/platform/src cat-file -e '59e0250ba63d31c41b92f7ec8430446810db8a74^{commit}' && echo "ok: 0.8.0 is there"
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/59e0250ba63d31c41b92f7ec8430446810db8a74/infra/single/install.sh -o /root/platform-install-0.8.0.sh && echo "ok: the script is there"
dc stop platform media
dc run --rm --no-deps platform python -m app.cli db-backup
dc run --rm --no-deps platform python -m app.cli db-downgrade 0010
PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 PLATFORM_SRC_REF=59e0250ba63d31c41b92f7ec8430446810db8a74 bash < /root/platform-install-0.8.0.sh
```

Per step (as for 0.7.1 below):

1. **Check that 0.8.0 is there, and the script in a file, before you stop anything.** If the
   second and third lines don't both say "ok", stop.
2. **Stop** (`dc stop platform media`).
3. **A fresh copy** with the current image. It says
   `De reservekopie staat in /data/backup/platform-0084-<tijd>.db (… MB).` If it says anything
   else, stop: no downgrade without this copy.
4. **The schema back to `0010`** with the current image, because only that one knows the newer
   migrations. `db-downgrade` says what goes away:

   > Alle opmerkingen onder mappen en bestanden gaan weg. De mappen en bestanden zelf blijven.
   > Alle passkeys gaan weg. Inloggen gaat daarna weer met wachtwoord (en 2FA); een nieuwere
   > versie vraagt om de passkeys opnieuw toe te voegen.
   > Alle agenda's en adresboeken gaan weg (afspraken, taken en contacten). Exporteer ze eerst in
   > je agenda- of contacten-app als je ze wilt houden.
   > De pagina Torrents gaat leeg: de verzoeken in eigen woorden en de lijst van zelf gekozen
   > downloads. Wat al in een bibliotheek staat, blijft.
   > Live tv gaat weg: de kanalen, de gids en de favorieten. De instellingen (m3u en gids)
   > blijven in de tabel setting staan; een nieuwere versie leest ze opnieuw.
   > Alle sportactiviteiten gaan weg (ook de bewaarde GPX- en TCX-bestanden erin). Download ze
   > eerst als je ze wilt houden; wat in Bestanden staat, blijft.
   > De keuze voor kopieën in het cluster per bibliotheek gaat weg. Staat er inhoud in blobs-r1/,
   > blobs-r2/ of blobs-r3/ (PLATFORM_BLOB_SPLIT), zet dan eerst elke bibliotheek op Standaard en
   > laat een ronde lopen: een oudere versie kijkt daar niet.
   > Het logboek van de account-resets en de openstaande reset-codes gaan weg. Een tijdelijk
   > wachtwoord dat nog niet gewijzigd is, blijft werken als gewoon wachtwoord: reset dat account
   > daarna opnieuw.
   > De gevolgde films en series, de verzoeken en de geschiedenis van de downloads en ondertitels
   > gaan weg. Je bibliotheken en bestanden blijven.
   > De beeldindex gaat weg. Je foto's blijven.
   > De gezichten gaan weg: wat de analyse vond, met de voorstellen en de groepen, en wie welk
   > bestand uploadde. Je foto's blijven.

   and asks for "ja". If the analysis was never on, there are no faces and no image index; then
   only who uploaded which file goes away. At the end: `De database staat nu op revisie 0010.` If
   it then says `De WAL is niet leeg: …` (exit code 3), the schema is back, but something still
   had the database open, and what was just deleted may still be in `platform.db-wal`. Check with
   `docker ps` that platform and media are really stopped, then run
   `dc run --rm --no-deps platform python -m app.cli db-checkpoint` until it says `De WAL is leeg.`
   If `db-downgrade` says anything else, stop, restore the copy from step 3
   (`backup/platform-0084-<tijd>.db`, see "Restoring a copy" above) and run the normal script of
   the branch.
5. **Install 0.8.0** with the script of `59e0250`. It first makes one more copy (now of `0010`;
   it replaces the `0010` copy from the update to the branch, and the copy from step 3 stays),
   builds the 0.8.0 image and starts it.

What stays: everything of 0.8.0. What is gone: who uploaded which file, and the faces and the image
index if the analysis was on. Some things from 0.8.1 stay behind that 0.8.0 does nothing with: the
lines `ANALYSE`, `ANALYSE_WORKER_KEY`, `MODELLEN_ROOT`, `SLEUTELS_ROOT` and `BEELD` in `.env`, and
the folders `/opt/platform/modellen` and `/opt/platform/sleutels/gezichten`. The 0.8.0 script
removes the `analyse` container when it starts the app (`--remove-orphans`).

**Forward again.** The script of the branch, without `PLATFORM_SRC_REF` (the same command as in
"Back to 0.7.1" below). The database migrates forward again at start. Who uploaded which file does
not come back: a file without that row counts as uploaded by the owner. The models are still
there, so the script fetches nothing again. Image search is then off for everyone (that switch was
in 0012); whoever had faces on gets a new scan.

## Back to 0.7.1

Only if 0.8.0 does not work well. Preferably not: whatever search and photos added is gone
afterwards. These are the commands, in this order, with the full commit of 0.7.1 (`80d5bb8`, the
last one before search and photos):

```bash
git -C /opt/platform/src fetch -q origin
git -C /opt/platform/src cat-file -e '80d5bb8ce9cd937534f06a5bc5e4f54ec8509ad1^{commit}' && echo "ok: 0.7.1 is there"
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/80d5bb8ce9cd937534f06a5bc5e4f54ec8509ad1/infra/single/install.sh -o /root/platform-install-0.7.1.sh && echo "ok: the script is there"
dc stop platform media
dc run --rm --no-deps platform python -m app.cli db-backup
dc run --rm --no-deps platform python -m app.cli db-downgrade 0009
PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 PLATFORM_SRC_REF=80d5bb8ce9cd937534f06a5bc5e4f54ec8509ad1 bash < /root/platform-install-0.7.1.sh
```

Per step:

1. **Check that 0.7.1 is there, and the script in a file, before you stop anything.** If the
   second and third lines don't both say "ok", stop: the rest only once the commit and the script
   are there. The script comes from the 0.7.1 commit itself, not from the branch: that way the old
   script runs with the old image. In a file, because `curl … | bash` with an address that does
   not exist gives one curl line and does nothing else; the app would then already be stopped with
   the schema rolled back.
2. **Stop** (`dc stop platform media`), so nothing writes to the new tables any more.
3. **A fresh copy** of the database as it is now, with the current image (`db-backup`, the same
   copy as the script's). It says
   `De reservekopie staat in /data/backup/platform-0084-<tijd>.db (… MB).` (in the Console that is
   `$DATA_ROOT/backup/…`). If it says anything else, stop: no downgrade without this copy. It
   replaces the previous copy of the same version; the copies of `0009`, `0010`, `0012` and `0013`
   (if there is one) stay.
4. **The schema back** with the current image, because only that one knows 0010 and later.
   `db-downgrade` first asks, if there are any, about album items that come from a smart album
   rule and are not shared: in 0.7.1 an album shares every item, so those items would suddenly be
   shared. Enter or "ja" removes them from the album first (the default). Then it says what goes
   away:

   > Alle opmerkingen onder mappen en bestanden gaan weg. De mappen en bestanden zelf blijven.
   > Alle passkeys gaan weg. Inloggen gaat daarna weer met wachtwoord (en 2FA); een nieuwere
   > versie vraagt om de passkeys opnieuw toe te voegen.
   > Alle agenda's en adresboeken gaan weg (afspraken, taken en contacten). Exporteer ze eerst in
   > je agenda- of contacten-app als je ze wilt houden.
   > De pagina Torrents gaat leeg: de verzoeken in eigen woorden en de lijst van zelf gekozen
   > downloads. Wat al in een bibliotheek staat, blijft.
   > Live tv gaat weg: de kanalen, de gids en de favorieten. De instellingen (m3u en gids)
   > blijven in de tabel setting staan; een nieuwere versie leest ze opnieuw.
   > Alle sportactiviteiten gaan weg (ook de bewaarde GPX- en TCX-bestanden erin). Download ze
   > eerst als je ze wilt houden; wat in Bestanden staat, blijft.
   > De keuze voor kopieën in het cluster per bibliotheek gaat weg. Staat er inhoud in blobs-r1/,
   > blobs-r2/ of blobs-r3/ (PLATFORM_BLOB_SPLIT), zet dan eerst elke bibliotheek op Standaard en
   > laat een ronde lopen: een oudere versie kijkt daar niet.
   > Het logboek van de account-resets en de openstaande reset-codes gaan weg. Een tijdelijk
   > wachtwoord dat nog niet gewijzigd is, blijft werken als gewoon wachtwoord: reset dat account
   > daarna opnieuw.
   > De gevolgde films en series, de verzoeken en de geschiedenis van de downloads en ondertitels
   > gaan weg. Je bibliotheken en bestanden blijven.
   > De beeldindex gaat weg. Je foto's blijven.
   > De gezichten gaan weg: wat de analyse vond, met de voorstellen en de groepen, en wie welk
   > bestand uploadde. Je foto's blijven.
   > Weg zijn daarna: de zoekindex, de plekken van foto's, de hashes voor duplicaten, de personen
   > die je met de hand benoemde en de regels van slimme albums. Bestanden, delingen en albums
   > blijven, en zoeken op naam werkt gewoon.

   and asks for "ja". Anything other than "ja" does nothing. At the end:
   `De database staat nu op revisie 0009.` If it then says `De WAL is niet leeg: …` (exit code 3),
   first run `dc run --rm --no-deps platform python -m app.cli db-checkpoint`, as for 0.8.0
   above. If `db-downgrade` says anything else, stop, and restore the copy from step 3
   (`backup/platform-0084-<tijd>.db`, see "Restoring a copy" above). Then stay on 0.8.0: the
   normal script of the branch ("Forward again" below), not the 0.7.1 one. That way you lose
   nothing.
5. **Install 0.7.1** with the 0.7.1 script. It builds the 0.7.1 image and starts it. The safety
   copies and `$DATA_ROOT/geo` stay; 0.7.1 does not use them.

What stays: your files and their versions, folders, shares, albums (without rules), accounts and
2FA, office and media. What is gone: the index (0.7.1 searches by name as before), place names,
places on the map, duplicates, people and the rules of smart albums.

**Forward again.** The script of the branch, without `PLATFORM_SRC_REF`:

```bash
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/claude/stappenplan-uitwerken-lu4uv3/infra/single/install.sh | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 bash
```

It first makes a new copy of `0009` (which replaces the previous one), migrates forward again,
and the background fills the index, the places and the hashes again (see the table under "Reading
the status"). People you named by hand, the rules of smart albums and who uploaded which file do
not come back.

The CI job `infra` really walks this path on every push (`infra/single/tests/test_install_search.sh
--stappen`, steps 6 and 7): with the script of `80d5bb8`, `db-downgrade 0009` and forward again.
