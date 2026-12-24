# Runbook: media

Media is video and music in the platform: libraries, the player, the music bar and the import.
Converting (ffmpeg) happens in a container of its own, the **media worker** `platform-media-1`:
without network, without your files, as a user of its own (uid 10002). The app hands it every file
it needs, and it hands the result back. What media is and how to switch it on and off is in
`infra/single/README.md` (Media). This runbook covers the status, the emergency exit, rolling back,
the cache, the TMDB key, the import, the load test and later a GPU.

Everything below happens in the container's (the LXC's) Console, as root, unless it says "on the
Proxmox host". `dc` is the function from the README (Handy commands): `docker compose` with exactly
the files of the install script, including those of media. The install script is always the newest
version:

```bash
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/main/infra/single/install.sh | bash
```

Below it is called simply "the script"; a setting goes in front, like
`curl … | MEDIA_SANDBOX=aan bash`. As long as this version is not yet on `main`, use the branch
address and `PLATFORM_BRANCH`, as in `infra/single/README.md`.

## What the script does on every run with media

1. It reads `MEDIA_SANDBOX` from the environment before `/opt/platform/.env` (only `aan` or `uit`;
   anything else stops the script right away, before anything changes).
2. Missing keys go into `.env`: `MEDIA_SANDBOX=aan`, `MAX_UPLOAD_BYTES` (50 GB, the largest upload)
   and `MEDIA_WORKER_KEY` (64 characters, made once, never replaced). The app and the worker prove to
   each other with that key that they are the real ones. An existing value always stays; `.env` keeps
   permissions 600.
3. It creates the folders `/tank/platform/media` (the cache) and `/tank/platform/import` (the
   import), owned by uid 10001.
4. If someone is watching, it says so before replacing ("Let op: er kijkt nu 1 persoon …"). It does
   not wait: that stream stalls for up to ±60 s, and the player then continues by itself.
5. It replaces the app and waits until `/health` answers.
6. Then it starts the worker (the same image as the app) and asks for the status
   (`app.cli media-status --wait 20`). Then office, and only then the app's old image is removed.
7. The final text says `Media: aan (afgeschermd).`, or why not.

The script never stops because of media. If the worker does not start, Docker's message is above it
and the rest keeps working; videos then only play if the browser can handle the file itself. Run the
script again later.

## Reading the status

```bash
dc ps
dc exec -T platform python -m app.cli media-status
dc exec -T platform python -m app.cli media-status --sessions
```

- `dc ps` shows `platform-media-1` as `healthy` (the healthcheck asks the worker every 30 s whether
  it is alive).
- `media-status` gives one line, like `Media: aan (afgeschermd, ffmpeg 7.1.5)`. Other lines:
  - `Media: aan (lokaal, zonder afscherming, …)`: the emergency exit is on (below);
  - `Media: aan, maar de worker is niet bereikbaar (…)`: see "The worker is gone";
  - `ffmpeg ontbreekt` or `Let op: de worker mist …`: the image was not built correctly; run the
    script again;
  - `afscherming niet gecontroleerd`: the worker's self-test could not check; see the logs.
  - `GPU: … (niet in gebruik)`: the worker sees a GPU; it is not used yet (below).
- `--sessions` also says who is watching now: `Kijkers: niemand`, or per person the title and how
  (`direct`, `remux`, `transcode 720p`, `audio`).

`/beheer` → **Media** (Alt+8) shows the same, and more: the worker and its self-test, ffmpeg, the
measurement (bench), the budget, who is watching (with **Stop** per session), why things were
converted in the last 7 days, the background (analyses, with **Retry failed**), the libraries, the
cache, the online metadata, the import, the settings and the load test.

**Messages.** At the top of `/beheer` you may see:

| Message | What it means | What you do |
|---|---|---|
| The media worker is not reachable | videos that need converting do not play; direct play and music the browser handles itself work | "The worker is gone" below |
| ffmpeg is missing or does not work | the worker lives, but cannot convert anything | run the script again (rebuilds the image) |
| The media cache is full | converting is slower; less than the margin free on the disk | "Cleaning the cache" below |
| The media worker runs without isolation | the emergency exit is on | back to `MEDIA_SANDBOX=aan` as soon as possible |
| The online metadata key no longer works | TMDB refuses the key | a new key (below) |
| Looking up online metadata has been failing for a while | TMDB or MusicBrainz is (briefly) unreachable | nothing; the app retries later by itself |

**The worker is gone.**

```bash
dc ps media
dc logs --tail 100 media
docker inspect --format '{{.State.OOMKilled}}' platform-media-1
```

- If the container does not run, or keeps restarting: run the script again.
- `OOMKilled` is `true`: the worker needed more than 3 GB (the limit of
  `compose.media-limits.yaml`). Set **Conversions at once** lower on `/beheer` → Media → Settings, or
  give the LXC more memory.
- If the log says something about the key (`MEDIA_WORKER_KEY`): never change it by hand; run the
  script again.

**Never `dc exec media …` without `env -i`.** An `exec` in the worker's container gets the
container's environment, and the key is in it. A program started like that is readable for every
other process of the same user, so also for an ffmpeg converting a strange file. If you do need to
look at something in that container, start it without environment:

```bash
dc exec media env -i PATH=/opt/venv/bin:/usr/local/bin:/usr/bin:/bin ffmpeg -hide_banner -version
```

Never `dc exec media sh` or `bash`. Usually it is not needed either: `dc logs media`, `media-status`
and `/beheer` → Media say enough.

## A video does not play on one device (playback diagnosis)

Background (how the server chooses direct, remux or transcode): [docs/media/afspelen.md](../media/afspelen.md).

If a film plays on the desktop but not on another device (Chrome on Android, a TV):

1. Open the film on that device and tap the **i button** in the player. If playback fails, the error
   dialog has an **Info (diagnosis)** button. The *Playback diagnosis* block shows:
   - **Engine**: MSE, MMS, native HLS or file (`<video src>`);
   - **Mode** and **Reasons**: direct, remux or transcode, and why not better;
   - **Container**, **Video codec**, **Audio codec** of the source;
   - **MSE can mime** and **canPlayType mime**: what the browser itself says about the format;
   - **canPlayType HLS** and **Profile engines**: Chrome on Android says `maybe` to HLS; the profile
     switches `native_hls` off there (only without MSE on);
   - **Fallback**: the player restarted via MSE, because the file did not play or stayed silent (no
     sound or no picture decoded after 3 s);
   - **Error code** and **Video error** (`MEDIA_ERR_*`).
   **Copy** puts the block as text on the clipboard (only via https).
2. The app's log has one line per play with the profile and the decision:

   ```sh
   docker logs <app-container> 2>&1 | grep afspelen | tail
   ```

   For example `afspelen node=… client='Chrome 142' base=web engines=mse file=video/mp4
   bron=matroska video=avc1.64001e[mse,file] audio=ac-3[file]/6ch -> remux (audio_codec,container)`.
   Between brackets is per codec what the client said: `mse` (in segments), `file` (as a file),
   `nee` (no), or `?` (not measured). A refusal ends in `-> geweigerd (<code>)`.
3. Compare with the same film on the desktop. A codec that only has `[file]` always gets converted
   via remux or transcode (AAC for the sound); if it still does not play, send the copied diagnosis
   along with the report.

## The emergency exit: media without isolation

If the worker does not start in its container and media must still work, ffmpeg can run in the app
itself, without the container of its own (the "local worker"):

```bash
curl -fsSL …/install.sh | MEDIA_SANDBOX=uit bash
```

The script puts `MEDIA_SANDBOX=uit` in `.env`, removes the container `platform-media-1` and restarts
the app; the app then starts the worker itself. The final text says `Media: aan, zonder afscherming
(…)`, and `/beheer` reports it as long as it is set like that. Everything works, but a malicious
video file that cracks ffmpeg is then inside the app, with all your files. Use it only temporarily.

Isolated again (this is also the default):

```bash
curl -fsSL …/install.sh | MEDIA_SANDBOX=aan bash
```

Media fully off (nothing of media runs, playback gives a clean message, your files and libraries
stay): `/beheer` → Media → Settings → untick **Media on**.

## Back to 0.6.0

**Preferably not the code.** If media is the problem, switch it off on `/beheer` (above): the app
stays the new version and keeps working without media.

**If the code really has to go back** to 0.6.0 (commit `263abd74d914a9811901e7570ed410866364f4b5`),
the database must first go back to revision 0007, because 0.6.0 does not start on a newer schema.
Everything below works with that commit only. If the tag `v0.6.0` exists (if it exists: `git -C /opt/platform/src tag -l v0.6.0` shows it),
it points to the same commit; still use the full hash below. The order is that of office
(`docs/runbooks/office.md`, "Rolling back the app"). Office simply stays on: 0.6.0 knows office.

1. First check that the old version is there, and fetch the current script into a file, before you
   stop anything:
   ```bash
   git -C /opt/platform/src fetch -q origin
   git -C /opt/platform/src cat-file -e '263abd74d914a9811901e7570ed410866364f4b5^{commit}' && echo "goed: 0.6.0 is er"
   curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/claude/stappenplan-uitwerken-lu4uv3/infra/single/install.sh -o /root/platform-install.sh && echo "goed: het script is er"
   ```
   If they do not both say "goed", stop here. With a version that does not exist, step 4 only fails
   once the app has stopped and the schema has been rolled back. And `curl … | bash` with an address
   that does not exist (like `main` as long as the newest version is on the branch) gives one line
   from curl and does nothing else: that is why the script goes into a file here. The address is
   that of the branch, as when updating; if the newest version is on `main`, `main` may be in the
   address, and in step 4 without `PLATFORM_BRANCH`.
2. Stop the app and the worker, so nothing writes to the media tables any more:
   ```bash
   dc stop platform media
   ```
3. Roll back the schema, with the current image (the command asks for "ja"):
   ```bash
   dc run --rm --no-deps platform python -m app.cli db-downgrade 0007
   ```
4. Install 0.6.0, with the script from step 1 and the commit from step 1:
   ```bash
   PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 PLATFORM_SRC_REF=263abd74d914a9811901e7570ed410866364f4b5 bash < /root/platform-install.sh
   ```
   Without `PLATFORM_SRC_REF` the script fetches the newest version (of the branch in
   `PLATFORM_BRANCH`, otherwise of `main`), and that moves the schema forward again at start. The
   script sees by itself that 0.6.0 has no media, and removes the worker. The final text says
   `Media: uit, want deze versie van het platform heeft nog geen media.`

Afterwards the libraries, the progress ("continue watching"), the playlists and the metadata are
gone (they were in the new tables). Your files, their versions and the accounts stay, as do the films
and music themselves: those are normal files. The TMDB key stays encrypted in the database; 0.6.0 does
not use it. The folders `/tank/platform/media` and `/tank/platform/import` and the Docker volume
`platform_media-run` stay and do no harm; the cache in `media` may be removed.

**Forward again:** run the script without `PLATFORM_SRC_REF`. The app moves the schema back to the new
revision itself at start; you create the libraries again, and the scanner finds everything back.

The install test (`infra/single/tests/test_install_media.sh --stappen`, step 4) walks through exactly
this.

## Cleaning the cache

The cache is in `/tank/platform/media`. The session segments and the converted music together are at
most 20 GB by default (`/beheer` → Media → Settings → **Cache (GB)**); the subtitles and preview
images (the sprites when seeking) together at most another quarter of that (5 GB at 20 GB). The app
cleans it up itself, every 5 minutes: the oldest segments first, never anything that is playing now,
and at an app start all session segments. A subtitle or preview image removed like that is made again
by the app when someone watches that film again. Covers and posters do not count: they do not come
back by themselves.

By hand: `/beheer` → Media → **Cache** → **Clean up** for a kind (running sessions, preview images,
music). What is playing now keeps working; the app makes the rest again when needed. Subtitles and
covers have no button there: subtitles are small and fall under the limit above, covers do not come
back by themselves.

If the disk is so full that the app no longer starts, remove only the session segments (they go at
start anyway):

```bash
dc stop platform
rm -rf /tank/platform/media/sessions
```

and then run the script again. Then first clean up whatever filled the disk.

**A long track does not play.** The music bar converts a track the browser cannot handle itself into
the cache. One track may take at most `cache_gb / 8` there (2.5 GB at 20 GB): a mix or audiobook in
Opus up to ±2.5 hours, in WAV or ALAC up to ±2.8 hours. Longer gives "cannot play" (415
`media_unsupported`, reason `too_large`). If you want it anyway, make the cache bigger.

## The TMDB key

Without a key (the default) the platform takes titles, years and episodes only from your file names
and from `.nfo` files next to them. With a key from [TMDB](https://www.themoviedb.org/) it also looks
up posters, descriptions and the right film. Music can use MusicBrainz and the Cover Art Archive;
they need no key. They are off by default (then the platform sends no album and artist names outside);
they can be switched on at `/beheer` → Media → Settings → **Use MusicBrainz for music**.

1. Create an account on themoviedb.org, and request a key under Settings → API (free, for personal
   use). Take the **API Read Access Token**: the long one, starting with `eyJ`. The short **API Key**
   (32 characters) does not work here; the platform refuses it right away.
2. `/beheer` → Media → **Online metadata** → **The TMDB key**: paste it and choose **Save key**. The
   platform tries it right away, and says so if it does not work.
3. **Test** tries it again later; **Remove key** removes it (what is already there stays).

The key is stored encrypted in the database, not in `.env`, and is never shown again, not on `/beheer`
either. If `/beheer` reports that it no longer works: create a new one on themoviedb.org and save it.

## Importing films, series and music

If you already have a collection (on a USB disk, a NAS or the Proxmox host), you put it into the
platform in one go with the import. Every file goes in as if you uploaded it: with an owner, with their
quota, deduplicated, with versions and bin.

**1. The folder.** In the LXC it is `/tank/platform/import`; in the app that folder is called
`/data/import`. On the Proxmox host it is the same folder under the path of the `/tank` mount point.
Find it on the host with:

```bash
pct config <container-id> | grep mp=/tank
```

If it is a ZFS volume (`mp0: tank:subvol-101-disk-0,mp=/tank`),
`zfs get -H -o value mountpoint tank/subvol-101-disk-0` gives the path on the host; the folder is then
`<that path>/platform/import`. If `/tank` is a normal folder of the host (`mp0: /tank,mp=/tank`), it is
`/tank/platform/import` on the host too. Below that folder on the host is called `IMPORT`.

**2. The files into it**, on the Proxmox host, a folder of its own per collection. For example from a
USB disk:

```bash
rsync -a --info=progress2 /mnt/usb/Films/ "$IMPORT/Films/"
```

**3. The permissions**, on the Proxmox host. The container is unprivileged: uid 10001 in the app is
uid 110001 on the host (10001 plus 100000). Root in the LXC cannot change the owner of the host's files
(they are `nobody`, 65534, there), so this must happen on the host:

```bash
chown -R 110001:110001 "$IMPORT"
```

**4. The check**, in the LXC:

```bash
ls -ln /tank/platform/import /tank/platform/import/Films | head
```

The third and fourth columns must be `10001 10001`. If it says `65534`, the `chown` was not on the
host or on another path. The import says so beforehand too: "N files the app cannot read" or "cannot
move".

**5. Import:** `/beheer` → Media → **Import**. Choose the **source folder** (what is in the import,
with the number of files and the size), the **owner**, the **target folder** (a folder of your own, or
someone else's home folder) and **how**:

- **Copy** (the default): the source stays. Reading is enough. It temporarily costs double the space;
  remove the source yourself when the import is done (`rm -r /tank/platform/import/Films`).
- **Move:** every file leaves the import folder as soon as it is in. It costs no extra space, because
  the import folder and the platform's files are on the same disk. For that the app must be allowed to
  write in the import folder (step 3 takes care of that).

Choose **Import**. The progress shows live below, with what was skipped and why (unreadable, or "in
use": a file that was still being written; a next import picks it up). At most one import runs at a
time. If you stop the app in the middle of an import, you lose nothing: just start it again
afterwards; what is already there is skipped.

The same works from the command line, also into someone else's subfolder:

```bash
dc exec -T platform python -m app.cli media-import /data/import/Films --naar /Films --eigenaar you@example.org
dc exec -T platform python -m app.cli media-import /data/import/Muziek --naar /Muziek --eigenaar you@example.org --verplaats
```

**6. A library.** The import puts files in a folder; you only see video and music under Media when
that folder is a library. The folder's owner chooses **New library** on Media, or opens the folder in
Files and chooses **Use as library** (films, series, music or videos). The scanner does the rest; with
a TMDB key posters come along too.

**7. Photos.** If you import photos, the platform already makes thumbnails during the import: first a
small one of everything, then the large versions. What someone looks at on Photos or in a folder goes
first. Whether everything is done you see on `/beheer` → **Tasks** under **Photos and videos**. If
something is listed as failed, or a video waits for ffmpeg, choose **Check everything**. In the LXC
it also works with `dc exec -T platform python -m app.cli previews-recheck`. How that works and what
was measured: [docs/fotos-indexeren.md](../fotos-indexeren.md).

## The load test on the LXC

The load test shows whether the LXC can handle three viewers at once that all need converting. It
makes its own sources (300 s 1080p, with ffmpeg), plays them with virtual players and measures the
start, the stalls and the API. Do it when nobody is watching; it takes 10 to 20 minutes. It refuses
when real conversions or a measurement are running, and stops by itself at a fourth ffmpeg.

1. **First the measurement:** `/beheer` → Media → **Measurement** → **Measure** (±1 minute). That way
   the platform knows what this CPU can do.
2. **Switch the test on** (it is off by default). Create a small file once and start the app and the
   worker with it (both: the app starts the test, the worker makes the sources, and without the line
   under `media` it refuses that):
   ```bash
   cat >/root/belastingtest.yaml <<'EOF'
   services:
     platform:
       environment:
         PLATFORM_MEDIA_LOADTEST: "1"
     media:
       environment:
         PLATFORM_MEDIA_LOADTEST: "1"
   EOF
   dc -f /root/belastingtest.yaml up -d media platform
   ```
   Wait until `dc ps platform media` says `healthy` again for both.

   If `MEDIA_SANDBOX=uit` is in `.env` (the emergency exit: there is then no `media` container), leave
   out the last three lines of the file (`media:` and what is below it) and start only the app:
   `dc -f /root/belastingtest.yaml up -d platform`. The local worker gets the load test along from the
   app. With the `media` block in it, `dc` then refuses ("service "media" has neither an image nor a
   build context").
3. **The test:** `/beheer` → Media → **Load test** → **Start load test** (3 sessions, 300 seconds). Or
   from the command line, with the result in a file:
   ```bash
   dc exec -T platform python -m app.cli media-loadtest --sessies 3 --duur 300 | tee /root/belastingtest.json
   ```
   Phase a (spread, with a seek) and b (all three at once) pass when every start is within 5 s,
   nothing stalls, and the API (p95) answers within 200 ms.

   **With your own films** (to calibrate the cost table with real content): pick films that need
   converting, an mkv with HEVC or a film above 4 Mbit/s (the test asks at most 4 Mbit/s; an H.264 film
   below that becomes remux and does not measure the conversion). The id is in the address when you
   play the film: `/kijken/<id>`. At most one film per session; with fewer films than sessions a film
   plays more than once:
   ```bash
   dc exec -T platform python -m app.cli media-loadtest --sessies 3 --duur 300 --film <id1> --film <id2> --film <id3> | tee /root/belastingtest-films.json
   ```
   The platform then makes no sources of its own. The report gives per player the mode (`mode`) and
   the rung (`height`); a film you may not read gives `not_found`. `--film` does not go together with
   `--extern` (phase c only plays its own sources).
4. **Phase c, the app restarts** (the players must then run outside the app). Start them in a
   container of their own:
   ```bash
   dc -f /root/belastingtest.yaml run --rm --no-deps -T platform python -m app.cli media-loadtest --extern http://platform:8080 --duur 300 | tee /root/belastingtest-c.json
   ```
   and in a second console, ±60 s later, restart only the app:
   ```bash
   docker restart platform-platform-1
   ```
   Phase c passes when every player plays again within 10 s after the restart and does not stall
   afterwards.
5. **Phase d, office restarts** (only with office on): start the test from step 3 again, and restart
   `docker restart platform-office-1` ±30 s later. `/beheer` → Media → Budget then says "Temporarily
   one core less: the document server is starting"; the test must still pass.
6. **Off again:** run the script again (without the file from step 2). The file may stay for a next
   time.

Keep the result (the JSON files, or the lines on `/beheer`). If a phase fails, set **Conversions at
once** or **Cores for converting** lower on `/beheer` → Media → Settings, and measure again.

**The measurement and the defaults.** The defaults (3 cores, 3 conversions at once) assume a CPU as
fast as the reference: the measurement then gives a factor `f` around 1.0. Admission reserves a small
conversion for every free slot. With 3 slots and 3 cores no viewer fits above `f` 1.6: everyone gets
"the server is too busy". If **Measurement** shows a factor above 1.6, set **Conversions at once** to 2
(that fits up to `f` 2.4). While the document server starts (2 to 3 minutes after an office start),
admission counts with one core less; with 3 slots nothing then fits above `f` ±1.07, and viewers wait
until it is done. The sandbox measured `f` 1.22–1.40.

## Later: a GPU

A GPU (for example the iGPU of an Intel processor) can make converting much cheaper, and probably
handle HDR and three times 1080p (not tested). The platform does not use one yet: everything works
with only the CPU, and a GPU will never be a requirement. Without a GPU `media-status` says nothing
about it (no line is added), and `/beheer` → Media → ffmpeg says "none (never needed)" for GPU. If the
worker sees one, `media-status` says `GPU: /dev/dri (vaapi, …) (niet in gebruik)` and `/beheer` shows
`/dev/dri` for GPU.

If you want that later, this is what is needed on the host and in the LXC (do not do it now; the
version that uses it will say exactly):

- on the Proxmox host: `ls -l /dev/dri` shows `renderD128`; the container's configuration
  (`/etc/pve/lxc/<id>.conf`) gets `dev0: /dev/dri/renderD128,gid=<gid of render in the LXC>`;
- in the LXC: the group `render`, and `ls -l /dev/dri/renderD128` works;
- in compose: the device and the group for only the worker (`devices` and `group_add`), and a driver
  in the image.

That gives the worker one extra device, and nothing else: no extra permissions for the LXC and no
privileged container.
