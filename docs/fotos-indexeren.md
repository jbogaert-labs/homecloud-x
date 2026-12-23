# Indexing photos: thumbnails, metadata and instant loading

Indexed here means: every photo and every video has a thumbnail (256 px), a large version (1024 px;
2048 px for what the browser cannot show itself, like HEIC, TIFF, PSD, JPEG 2000 and camera RAW) and
its metadata (capture date, dimensions, camera, duration). Location (GPS), text in photos and faces
are not part of it; that is a separate step.

The code: `api/app/previews.py` (the tasks), `api/app/render.py` (the render process),
`api/app/jobs.py` (the queues), `web/src/photos/live.ts` (updating thumbnails live) and the Tasks tab
on `/beheer` (`web/src/admin/Jobs.tsx`). The before and after measurements are below under
"Measured".

## How a photo gets its thumbnail

**Two rounds.** All new content (upload, import, office, public upload) gets a `preview` task. For a
JPEG, a camera RAW (the embedded JPEG) and a HEIC (the embedded thumbnail, as an iPhone puts in) it
first makes only the thumbnail, with the capture date and the rest of the metadata. That costs a
12 MP JPEG 50 ms instead of 425 ms. The large version follows as a `preview.large` task, only when no
thumbnails are waiting any more. If someone opens such a photo in the viewer, its large version goes
right away (see below). Until then the viewer shows the thumbnail, asks for the detail again as long
as only the thumbnail exists (and when logged in also on `preview.ready`), and switches to the large
version as soon as it is there. For a RAW or HEIC, which the browser cannot show itself, that used to
stay at 256 px. If such a photo (RAW, HEIC, TIFF, PSD) has nothing at all yet when you open it, it
says "The preview is being made…" until the preview is there (`ZoomView`). It used to say "This image
cannot be shown.", and that stayed even after the preview arrived (the follow-up check: a PSD stayed
empty for 75 s like that, until you reopened it). If the second round fails even after the last
attempt, the thumbnail stays and the photo gets `large_failed` in its metadata: `/beheer` then counts
it separately, the viewer stops asking, and **Check everything** tries again.

**What you look at comes first.** The timeline (`GET /photos`), a folder (`POST /previews`) and the
viewer move the waiting tasks of what they show to the front of the queue, the last viewed first. The
timeline and a folder do that only for the thumbnail (they show no more); the viewer also for the
large version. What is moved forward goes before everything, also before the thumbnails of an import
(`jobs._fronted_filter`). So a new upload during a big import does not have to wait behind the whole
import. Within one move the order is that of the screen: the timeline moves a whole page (up to 500)
forward, and what is at the top goes first. That used not to be so: the whole page got the same
place and then the oldest task went first. In an import the newest photos are at the top and their
tasks are the youngest, so the visible thumbnails came last (the follow-up check, see "Measured").
This happens only after the response, in a session of its own (`previews.to_front`): writing
sometimes waits for SQLite, and the response does not need to wait for that. Whoever reloads the
same photos within 10 seconds writes nothing (`jobs.FRONT_AGAIN`).

**A queue of its own that does not crowd out the rest.** Previews have their own queue (`preview`)
with one worker fewer than the number of cores (configurable, see below). The render process runs at
`nice 10`, so uploads, the API, office and playback go first. A preloaded forkserver makes a process
of its own per photo (`render.serve`). The time and memory limits still apply per photo, but Python
and Pillow do not have to start up every time (272 ms instead of 493 ms per JPEG). If the forkserver
does not start, every preview gets its own new process again, as before. A new task only wakes the
workers of its own queue.

**The forkserver shields no less than the separate process of before** (checked after the review,
also as `nobody` as in CI). It is itself started as a new process (`python -I`, working dir `/`, only
`PATH`, `LANG` and `HOME`), not forked from the app: its memory holds no app secrets. A child of it
has the same environment, no open files or sockets of the app (only `/dev/null` and its own output
files), the same limits (memory via `RLIMIT_AS`, `nice 10`), a session of its own, and runs in a copy
of the forkserver: what a malicious photo changes in one child, the next does not see. What the
check after the review still found, and what is different now:

- A video gets the media worker's key along. Via the forkserver it stayed in its memory, and every
  following child inherited it, also one decoding a photo. A request with the worker now always
  gets a process of its own.
- Aborting (the time limit, or the app stops) right after sending, before the pid was back, let the
  child run on without a time limit; and the forkserver reported the pid before the child had a
  session of its own, so `killpg` could miss it. Now the pid only comes after the `setsid`, and
  aborting waits for the pid to stop the child anyway.
- If the forkserver died during a render, the child ran on with nobody watching the time limit. Now
  its children go along (`PR_SET_PDEATHSIG`); also when the app dies.
- If the forkserver stops (crashed, killed) or no longer answers, the next preview starts a new one
  (at most once per 30 s, `previews.RESTART_SECONDS`; until then a process of its own per photo). A
  render running at that moment fails and comes back as a normal new attempt. Before, it stayed a
  process per photo until the app restarted, and a forkserver that did not answer left every preview
  hanging until the time limit.

**Nothing stays silently without a thumbnail:**

- A JPEG up to 4× `preview_max_pixels` (so 400 MP: panoramas and a phone's 200 MP mode) is decoded
  scaled down. Other formats keep the 100 MP limit.
- A truncated JPEG (an interrupted sync) still gets a thumbnail; what is missing is grey.
- Camera RAW (CR2, CR3, NEF, NRW, ARW, DNG, ORF, RW2, RAF, PEF) gets the embedded JPEG as preview and
  is on the timeline. The search for that JPEG has a fixed work limit (`render.RAW_STEPS`): a crafted
  file with a JPEG header every few bytes keeps a worker busy for at most a fraction of a second
  (used to be up to the 300 s time limit, for three attempts). PSD and JPEG 2000 get a preview too.
- A video that failed because the media worker had no ffmpeg comes back by itself as soon as the
  worker is healthy.
- A video that waited because the media worker was not there (yet), for example just after the app
  started, goes right away as soon as the worker is back (`previews.worker_back`, from the health
  loop), not only after 5 minutes.
- Uploading the same content again retries a failed preview.
- If a preview's file is missing on disk, it is made again as soon as someone requests it (until
  then 404).
- What failed or got no preview comes back with **Check everything** (below).

## Instant loading

- A preview address stays the same until the next boundary of its period and keeps working that long
  afterwards. The browser may keep a thumbnail as long as the address is valid (`Cache-Control:
  max-age` is what is left; used to be always a day). So within a period a second visit takes the
  thumbnails from the cache. The period in the app is 6 hours by default (`PLATFORM_PREVIEW_URL_HOURS`,
  never shorter); behind a public link always 6 hours (`previews.PUBLIC_PERIOD`), also in the link's
  viewer.
- The web app asks for addresses again after 5 hours (`STALE_MS` in `web/src/browser/previews.ts`).
  If an address is valid longer, it gets the same address back and the image keeps coming from the
  cache.
- When a thumbnail is ready (`preview.ready`), the timeline (or the album) asks only for the addresses
  of those photos (`POST /previews`, at most once per 500 ms) and puts the thumbnail in the
  placeholder. The page used to reread the months and all visible sections on every ready thumbnail
  (9 to 13 requests per second per open tab during an import). The months are now only reread on
  `node.*` (a file added, removed or moved), after reconnecting, or when the capture date from the
  photo moves it to another day (`preview.ready` with `dated`). That happens at most once per second.

**To decide:** a longer period in the app, for example a week (`PLATFORM_PREVIEW_URL_HOURS=168`).
Then the browser fetches the thumbnails at most once a week instead of every 6 hours. But a preview
address is signed on the content, not on the user: after a revoked share, a block or a removed guest,
an address already handed out still works for two periods (with a week: 14 days, now 12 hours), also
for whoever it was forwarded to. Only for that one thumbnail or large version, and only with the
content of then. Behind a public link it always stays 12 hours. The build was first set to 7 days; the
review found that too generous without an explicit decision, so the default is back to 6 hours.

## Seeing on /beheer whether everything is indexed

`/beheer` → **Tasks** has **Photos and videos** at the top:

- "x of y have a thumbnail, n in the queue, m failed";
- if needed: how many still get a large version, for how many the large version failed (they do have
  a thumbnail), how many cannot get a preview (unreadable, or a type without preview) and how many
  videos wait for ffmpeg in the media worker.

**Check everything** puts everything without a (complete) preview back in the queue, also what failed
and photos or videos with "no preview". It also remakes a preview whose file is missing on disk, and
gives a photo with only a thumbnail its second round back. Then the metadata (photometa) and outdated
previews get their turn. It runs in chunks of 500 as a background task (`preview.recheck`); the app
stays usable. Pressing twice does not start it twice, not even at the same time (two tabs or two
administrators: a lock in the app, `previews.queue_recheck`; six at once used to give five chains).
Only the command line and the button at exactly the same moment can still give two; the second then
stops after its first chunk of 500.

The same from the command line, in the LXC:

```bash
dc exec -T platform python -m app.cli previews-recheck
```

## Settings

| environment variable | default | what |
|---|---|---|
| `PLATFORM_PREVIEW_WORKERS` | `0` | workers for previews; 0 = one fewer than the number of cores (at least 1) |
| `PLATFORM_PREVIEW_MEMORY_MB` | `1536` | memory limit per render process |
| `PLATFORM_PREVIEW_MAX_PIXELS` | `100000000` | limit for one image; a JPEG may be 4 times as much |
| `PLATFORM_PREVIEW_URL_HOURS` | `6` | how long a preview address stays the same in the app (at least 6; see "To decide") |
| `PLATFORM_JOB_TIMEOUT` | `300` | how long one task may take |

## Database: migration 0009

Migration 0009 only adds two indexes: `ix_job_queue` on the queue (a claim cost 73 ms with 50,000
previews in the queue, now 6.6 ms) and `ix_blob_ref_count` (cleaning up unused content). It runs by
itself at start.

**Back to 0.7.0:** 0.7.0 does not start on revision 0009. First roll back the schema, with the current
image and the app stopped, then install 0.7.0. The steps are in [runbooks/media.md](runbooks/media.md)
("Back to 0.6.0"); there use `db-downgrade 0008` instead of `0007`, and the commit of 0.7.0:

```bash
dc stop platform media
dc run --rm --no-deps platform python -m app.cli db-downgrade 0008
```

Nothing is lost: the indexes are only removed.

## Measured

On a machine with 4 cores, the app on 3 (`taskset`), with 539 files (500 JPEGs of 12 MP, HEIC, PNG,
TIFF and 4 videos; 1.6 GB). Before is commit `1130e1b`.

| | before | after |
|---|---|---|
| import with /fotos open: all thumbnails | 190.7 s | 103.5 s |
| same: thumbnails after 30 / 60 / 90 s | 93 / 173 / 264 | 184 / 341 / 502 |
| same: import itself done | 59 s | 90 s (without a tab see below) |
| backlog of 540: all thumbnails | 151.5 s (3 workers) | 64.3 s (2 workers) |
| new upload behind ~530 waiting | 18.7 s | 0.16 s |
| /fotos open during the backlog: everything painted | 148.5 s | 5.3 s |
| same: `GET /photos` + months in 150 s | 1185 + 198 | 6 + 1 |
| `GET /photos` during the backlog (p50 / p95) | 99 / 275 ms | 84 / 141 ms |
| claiming a task with 50,000 in the queue | 73 ms | 6.6 ms |
| loading /fotos, folder (everything indexed) | 1.0-2.0 s | same |

At 50,000 photos (derived): all thumbnails in about 1.7 hours, everything in 3.7 hours (was 4.9
hours, with the visible photos last).

The review also measured the import without an open tab, and then the same way before and after: a
smaller import of 159 photos, 3 times per side, the app on 3 cores. Here it first said "after without
open tab 65 s" next to "before with open tab 59 s"; that comparison made the slowdown look smaller
than it is.

| without an open tab, 159 photos (3 times) | before | after |
|---|---|---|
| import itself done | 17.9 / 19.1 / 11.9 s | 23.0 / 20.4 / 21.5 s |
| all thumbnails | 49.1 / 55.5 / 46.6 s | 24.6 / 22.0 / 23.1 s |
| everything, the large versions too | 49.1 / 55.5 / 46.6 s | 47.2 / 45.0 / 45.2 s |
| `GET children` during the import (p50) | 40 / 39 / 27 ms | 57 / 56 / 60 ms |
| requesting previews during the import (p50) | 37 / 39 / 30 ms | 54 / 51 / 48 ms |
| CPU time of the app | 115 / 112 / 105 s | 94 / 88 / 90 s |

So the import itself is about a third slower (on average +33 %, the median +21 %), and API requests
take about one and a half times as long during the import (the median stays under 0.1 s). On the
other hand all thumbnails are ready twice as early and everything together costs slightly less time
and CPU.

The follow-up check after the review measured with 151 mixed files (100 JPEGs, PNG, TIFF, HEIC, PSD,
JPEG 2000, camera RAW, GIF, WebP, broken and truncated, 2 videos), the app on 3 cores: first a normal
upload, then all previews removed and queued again, the top of the timeline last (as after an
import). The top 24 here were the heavy types (TIFF of 18 MB, HEIC, PNG, JPEG 2000).

| follow-up check, 151 files | before the check | after |
|---|---|---|
| every file a thumbnail or a reason on /beheer | 146 + 4 "without preview" (150 contents) | same |
| /fotos open: the 24 visible cells painted | 25.2 s (last) | 10.2 s (119 still waiting) |
| `GET /photos` during the backlog (p50 / p95 / max) | 38 / 74 / 246 ms | 38 / 64 / 172 ms |
| RAW in the viewer, 112 large versions queued: 2048 visible | | 3.1 s (107 still waiting) |
| PSD in the viewer before its first preview | stayed "cannot be shown" | visible after 9.9 s |
| "Check everything" six times at once | 5 chains | 1 |

The PSD only got its turn after 9.9 s because the timeline had moved it forward 3 s earlier: within
`FRONT_AGAIN` (10 s) the viewer does not move it forward again either (see "Still open").

## Still open

- **HTTP/2.** The browser opens 6 connections per host, and one of them holds the live stream. On a
  first visit thumbnails therefore wait 84 to 402 ms for a connection. uvicorn only speaks HTTP/1.1;
  HTTP/2 needs a new dependency or a proxy in front. That is why this was not built.
- **Camera RAW and iPhone HEIC** are tested with imitated files, not with real photos from a camera
  or iPhone.
- **The render process runs as the same user as the app**, with or without forkserver. A decoder
  that is really taken over can thus read the app's environment (`/proc/<pid of the app>/environ`, so
  `PLATFORM_JWT_SECRET` if it is there), and also the database and the blobs. The bare environment of
  the render process only prevents secrets from going along by accident, not an attacker fetching
  them. That was exactly the same before this work; closing it needs the app itself non-dumpable
  (`PR_SET_DUMPABLE 0`) or rendering under a user of its own. Not built: that affects the whole app,
  not just the photos.
- **The import itself is slower**, even with nobody watching: measured the same way about a third
  (see "Measured"; with /fotos open 59 to 90 s). The thumbnails now keep up with the import and
  share the event loop, the SQLite writer and the storage lock (`BlobStore.lock`) with it. The
  thumbnails do arrive twice as early, and everything together is not done later. Less slowdown needs
  a finer lock or throttling previews while an import runs; that is not built.
- **A conditional request** (`If-None-Match`) on a thumbnail still returns 200 with the whole
  content, not 304. With `immutable` and a valid `max-age` the browser does not ask.
- **An open folder reloads** on every new connection of the live stream (`folderStore`, unchanged).
  That sometimes fetches the folder's thumbnails twice.
- **The viewer sometimes waits up to 13 s for a thumbnail.** What the timeline or a folder moved
  forward in the last 10 s (`jobs.FRONT_AGAIN`), the viewer does not move forward again either; it
  gets its turn in the page order, or at the viewer's next request (every 3 s) once those 10 s are
  over. The large version does not have that: only the viewer queues it.
- **"Check everything" can briefly put a photo back.** If a thumbnail finishes while the chain looks
  at its chunk of 500, it can still see that photo as "waiting" and queue it again
  (`previews._again`). Until it is made once more, it is back on "waiting" and its thumbnail is
  briefly gone. Only during a backlog, and only if someone presses then.
- **Command line and button at once.** `app.cli previews-recheck` is a process of its own; if someone
  presses the button at exactly the same moment, two chains can be queued. The second stops after its
  first chunk.
- **Which files have no preview** /beheer only shows as a count ("4 without preview"), not by name.
