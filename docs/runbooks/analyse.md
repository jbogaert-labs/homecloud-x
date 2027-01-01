# Runbook: the analysis (faces and search by image)

The analysis is the part of the platform that looks at photos with models: finding faces and
searching by what is on a photo. The computing happens in a container of its own,
`platform-analyse-1`: without network, read-only, as a user of its own (uid 10003), without
capabilities. Per photo the app gives it only the preview (as a file that is already open, never a
path), and gets boxes and numbers back. What the analysis is and how to switch it on and off is in
`infra/single/README.md` (Faces and image search: the analysis container). This runbook covers
what the script does, the status, the isolation, switching off, the models, the keys and going back
to 0.8.0; the search-by-image part is under "Search by image".

**Since 0.8.1 the analysis is on by default.** Without `ANALYSE` in `/opt/platform/.env` the script
adds `ANALYSE=aan`, fetches the models and starts the container. For every user faces and search by
image then stay off until they switch them on under Account → Photos. Rather without:
`ANALYSE=uit` (below, "Switching off and on again"); then the script does what 0.8.0 did. What faces
do and store: [gezichten.md](gezichten.md).

Everything below happens in the container's (the LXC's) Console, as root. `dc` is the function from
the README (Handy commands): `docker compose` with exactly the files of the install script; if the
analyse container is there, also `compose.analyse.yaml` and the limits. The install script is always
the newest version:

```bash
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/claude/stappenplan-uitwerken-lu4uv3/infra/single/install.sh | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 bash
```

Below it is called simply "the script"; a setting goes in front, after `PLATFORM_BRANCH`, like
`curl … | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 ANALYSE=uit bash`. As long as 0.8.1 is
not on `main`, `PLATFORM_BRANCH` always belongs there, as in `infra/single/README.md`.

## What the script does on every run with the analysis

1. It reads `ANALYSE` from the environment before `/opt/platform/.env`. Only `aan` or `uit`; anything
   else stops the script right away, before anything changes.
2. If there is no `ANALYSE` in `.env` and you do not ask for it, the default applies: since 0.8.1
   `aan`. (Up to 0.8.0 it was off, and it stopped here: no "Analyse" step, no line in the final text.)
3. With `aan` these go into `.env` (permissions 600), if they are not there yet: `ANALYSE=aan`,
   `ANALYSE_WORKER_KEY` (64 characters, made once and never replaced, not even after off and on
   again), `MODELLEN_ROOT=/opt/platform/modellen`, `SLEUTELS_ROOT=/opt/platform/sleutels/gezichten`
   and `BEELD=aan`. An existing value always stays. With `ANALYSE=uit` only that line is added or
   changed; it stays afterwards, even if a next run passes no `ANALYSE`.
4. **The folders.** `MODELLEN_ROOT` becomes a folder owned by root (0755), `SLEUTELS_ROOT` a folder of
   the app (uid 10001, 0700). The script refuses, with an explanation, if a path is not absolute,
   contains `.` or `..`, lies under `DATA_ROOT` (or `DATA_ROOT` under it), if one lies inside the
   other, or if a part of the path is a symlink, not a folder, not owned by root or writable by
   others. Then the platform runs without analysis this time; nothing has been created.
5. **The models**, according to `api/app/analyse/models.lock` of the version being installed:
   - a model that is already there with the right size and sha256 is skipped;
   - otherwise: first it checks whether there is room (what is needed plus 100 MB), then
     `curl --retry 3 --max-filesize <bytes>` into a temporary root folder in `MODELLEN_ROOT`, then
     the size and the sha256, and only then it puts the file in place (0644, owned by root, with a
     rename: it does not follow a symlink at that place, it refuses it);
   - if that fails, it is **not fatal**: `Let op: <naam> kon niet geladen worden; gezichten wachten
     tot de volgende installatie.` The container starts anyway, and says `models_missing`;
   - an `*.onnx` no longer in `models.lock` is removed (`Oud model weg: …`);
   - if less than 105 MB is free in `DATA_ROOT`, it says `Let op: weinig ruimte in <DATA_ROOT> voor
     de gezichten (105 MB aangeraden; ±90 MB per 100.000 gezichten). De analyse gaat door.` It is a
     warning, not a stop;
   - the licences (`yunet-MIT.txt`, `sface-Apache-2.0.txt` and, for search by image,
     `siglip2-Apache-2.0.txt`) go next to the models.
6. **The start**, after the app and media: `up -d --no-deps analyse`, with `--force-recreate` if a
   model changed (the worker reads the models at start). Then `app.cli analyse-status --wait 20`. If
   the start fails, or the status is not `ok`, only `Let op: …`: the platform keeps working.
7. **The final text** says `Gezichten (de container analyse): aan; elke gebruiker zet het zelf aan
   (Account → Foto's).`, or why not, and how to continue (retry, off, on).

## Reading the status

```bash
dc exec -T platform python -m app.cli analyse-status
```

When everything is fine, with the search-by-image model (the limits only if the kernel can set
them):

```
Analyse: ok
  model face_detection_yunet_2026may.onnx (versie ebafce4e3c11): klopt
  model face_recognition_sface_2021dec.onnx (versie 0ba9fbfa01b5): klopt
  model siglip2-b32-256/beeld.int8.onnx (versie ddc76fc08a1c): klopt
  model siglip2-b32-256/tekst.int8.onnx (versie 258337dbc659): klopt
  model siglip2-b32-256/tokenizer.bin (versie 1516dde1739c): klopt
  model siglip2-b32-256/meta.json (versie dfb3d153f941): klopt
  model siglip2-b32-256/siglip2-Apache-2.0.txt (versie 0d542e0c8804): klopt
  grenzen: 1 cpus, 3072 MB geheugen
  opdrachten: cancel, caps, embed_image, embed_text, faces, forget, group, rank
```

The first line is the status: `ok`, `off`, `down (<reason>)` or `models_missing (<models>)`. Then,
if the worker answers: per model whether it matches (the version is the start of the sha256, in the
order of `models.lock`), the limits the container itself sees, and the commands the worker knows.
There are eight: `caps` and `cancel`, `faces` and `group` for faces, and `embed_image`, `embed_text`,
`rank` and `forget` for search by image. The five lines under `siglip2-b32-256/` only appear once
that folder exists, so after the conversion (with `BEELD=uit` never); the conversion's sources
never. The exit code is 0 for `ok` and `off`, otherwise 1 (with `--wait N` always 0).

| The first line | What it means | What you do |
|---|---|---|
| `Analyse: off (de analyse staat uit (PLATFORM_ANALYSE_ENABLED))` | the app started without `compose.analyse.yaml` | switch on with the script and `ANALYSE=aan` |
| `Analyse: down (de socket van de analyse is er niet (draait de container analyse?))` | the container does not run, or is still starting | `dc ps analyse` and `dc logs --tail 50 analyse`; then the script again |
| `Analyse: down (PLATFORM_ANALYSE_WORKER_KEY ontbreekt of is korter dan 32 tekens)` | the `ANALYSE_WORKER_KEY` line in `.env` is gone or too short | the script again: it makes a new one |
| `Analyse: down (de analyse bewijst zich niet: …)` | the app and the container have different keys, or something else listens on the socket | the script again (it starts both with the same `.env`) |
| `Analyse: down (de afscherming van de container analyse klopt niet (de zelftest faalde))` | the worker's self-test found something open (network, writable, capabilities, …); it then accepts nothing | see "Checking the isolation"; do not "fix" it by removing the isolation |
| `Analyse: down (de analyse antwoordt niet binnen 5 s)` or `… weigert de verbinding` | the worker hangs or restarts | `dc logs --tail 50 analyse`; `dc restart analyse` |
| `Analyse: models_missing (een model ontbreekt of klopt niet: …)` | a model is missing, or its bytes do not match `models.lock` | the script again; it fetches what is missing |

`docker inspect --format '{{.State.Health.Status}}' platform-analyse-1` says `healthy` as soon as
the worker answers on its socket; a worker that refuses everything because of a failed self-test
becomes `unhealthy`.

**Memory on the LXC.** The container may use at most 3 GB (`mem_limit: 3g`). After a few days of
background work (the first round of faces and images) this shows how much it used at its peak, and
whether the kernel killed a process of it [not tested in the sandbox: the container runs without that
limit there]:

```bash
docker inspect --format '{{.State.OOMKilled}}' platform-analyse-1
dc exec -T analyse /usr/bin/env -i /bin/cat /sys/fs/cgroup/memory.peak /sys/fs/cgroup/memory.events
```

`OOMKilled` should be `false`. `memory.peak` is the peak in bytes since the container started; under
2.5 GB the design's gate is met. `memory.events` should say `oom_kill 0`. If you see anything else,
tell the developer, with those three numbers.

## Checking the isolation

At every start the worker checks itself whether it is isolated (the self-test): uid 10003, no
capabilities, `no-new-privileges`, no network except `lo`, `/` and `/models` not writable, `/data`
empty, no `/keys` folder, a file of the app (`/srv/zelftest-10001`) not openable, the copy of python
for the children and the socket's folder. If something fails, it does listen, but refuses every
command, and the reason is in the log:

```bash
dc logs analyse | grep -F 'de afscherming faalt'
```

Running the self-test separately, with the result as JSON (`ok`, `problems`, and per check what it
saw). Always with `env -i`: a `dc exec` without it gets the container's environment, with the key in
it.

```bash
boot=$(docker inspect --format '{{index .Config.Cmd 3}}' platform-analyse-1)
dc exec -T analyse /usr/bin/env -i PATH=/opt/venv/bin:/usr/local/bin:/usr/bin:/bin python -I -c "$boot" /srv --selftest --models /models
```

Run separately like that it does not look at the socket (that belongs to the process already
running); the rest is the same check. What it refuses changes nothing in the platform: the app waits
with faces until the status is `ok` again.

**Never** `dc exec analyse` without `env -i`, and never remove the isolation in
`compose.analyse.yaml` (`read_only`, `network_mode: none`, `cap_drop`, `user`): the models read
images that can come from anyone.

## Switching off and on again

```bash
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/claude/stappenplan-uitwerken-lu4uv3/infra/single/install.sh | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 ANALYSE=uit bash
```

No download and no container any more: the app starts without `compose.analyse.yaml`, and
`--remove-orphans` removes the container. The final text says where the models are; they stay there
until you throw the folder away yourself:

```bash
rm -rf /opt/platform/modellen
```

(only with the analysis off; with it on the next script fetches them again). On again: the same
command with `ANALYSE=aan`. The key in `.env` stays the same. `ANALYSE=uit` stays in `.env`: a next
run without `ANALYSE` also leaves the analysis off. The script then says
`Analyse: uit (ANALYSE=uit in /opt/platform/.env)`.

**Off after it was on.** The app then does what 0.8.0 did again. The face and search-by-image routes
return `501` (like the empty routes of 0.8.0), the switches under Account → Photos disappear, and in
the response for `/beheer` the face and image parts are empty (`null`). The web says on `/beheer`
that faces and search by image are not running ("the analysis is off, or not fully installed"), and
points to the line **Gezichten (de container analyse)** in the install script's final text: that says
why (`uit (ANALYSE=uit)`, or `uit, want …`). A normal user only sees that search by image is off on
this server and that the administrator can switch it on, without path or variable. You see the same
empty blocks with `ANALYSE=aan` if the analysis does not run after all: on PostgreSQL, if the script
refused a folder, or without the face keys folder. Then `ANALYSE=aan` does not help; the line in the
final text says what does. Switching off erases nothing: the faces, the image vectors and the keys
stay, and are back as soon as the analysis is on again. If you really want them gone, erase them
first with the analysis on (per user "off" under Account → Photos, or on `/beheer` "Allow face
recognition" off and "Erase image index") and only then switch the analysis off.

## The keys

- **`ANALYSE_WORKER_KEY`** in `.env`: the app and the worker prove to each other with this key that
  they are the real ones. It only goes to the app and the container through the environment, never in
  a command, a log or an error message; the worker takes it out of its environment before doing
  anything else, and its children never get it. It must differ from the media worker's key and from
  the app's secret; otherwise the status says `down` (`key_reused`).
- **`SLEUTELS_ROOT`** (`/opt/platform/sleutels/gezichten`, 0700, owned by the app): there the app keeps
  per owner the key that encrypts the face vectors. It is deliberately outside `/tank`: a snapshot of
  `/tank/platform` then does not have the keys, and "off" for faces (the key gone) works for that
  snapshot too. A snapshot or backup of the whole container (the root disk) does have them. What is in
  that folder, how to erase it and how to keep it out of a container snapshot too:
  [gezichten.md](gezichten.md).

## In the cluster (PostgreSQL, from 0.8.2)

In the ClusterForge cluster the platform runs on PostgreSQL, without `install.sh`. The template
switches the analysis on with the parameter **Gezichten en zoeken op beeld**. Instead of `dc` use
`platform-ctl.sh compose` on the node with the VIP (see [cluster.md](cluster.md)), for example
`platform-ctl.sh compose exec -T platform python -m app.cli analyse-status`.

- **On PostgreSQL the analysis is only on with `PLATFORM_ANALYSE_POSTGRES=true`**, and with the
  triggers of migration 0013. ClusterForge `main` sets that variable since `26879dd` (ClusterForge PR
  #162), only with the analysis on. The key sync with deletion only comes with PR #163. That is why
  **Gezichten en zoeken op beeld** stays off as long as PR #163 is not on the cluster: otherwise a key
  stays on the other nodes after "off" (the steps: [cluster.md](cluster.md#from-081-to-082)). Do not
  switch the variable on yourself either. With the analysis on but without the variable (a ClusterForge
  from before `26879dd`) `analyse-status` says `down (op PostgreSQL staat de analyse uit tot
  ANALYSE_POSTGRES=true …)` and `/beheer` "ANALYSE_POSTGRES staat uit".
- **The keys are per node.** The `platform-sleutels` sync copies them from the node with the VIP to
  the others, with deletion, only behind `platform-ctl.sh sleutels-klaar`
  ([cluster.md](cluster.md#the-face-keys)).
- **Off in the cluster**: the parameter **Gezichten en zoeken op beeld** off and **Apply**, then
  `platform-ctl.sh restart-if-changed` as a separate command on the whole cluster (ClusterForge does
  not restart the platform itself after another parameter). The platform restarts on the node with
  the VIP, with a dump first; `PLATFORM_ANALYSE_POSTGRES` drops out and the analyse container no
  longer starts. Then the app does what is described above under "Off after it was on". Nothing is
  erased: the faces, the image vectors and the keys stay, also on the other nodes. If you want them
  gone, erase them first with the analysis on, as above.
- **The `analyse` queue only runs on the node with the VIP.** The first round: ±2.2 to 2.5 hours
  (faces) and ±32 minutes (image) per 55,000 photos on one core (an estimate). Count on 12 to 16 GB
  RAM per node. Every node fetches the models itself.
- **After a failover** the analyse container starts on the new node. If a key is missing there, that
  owner's scan waits and `/beheer` says "key missing" ([cluster.md](cluster.md#the-face-keys) says
  what to do then). The manual test: [cluster.md](cluster.md#the-manual-failover-test).

## Back to 0.8.0

As in `docs/runbooks/zoeken.md`, "Back to 0.8.0 from `59e0250`", also with the analysis on. The 0.8.0
script does not know the analysis: it starts the app without `compose.analyse.yaml`, and
`--remove-orphans` removes the container. `.env` (with `ANALYSE=aan`, `BEELD=aan` and the key), the
models and the keys stay. Forward again: the branch's script, without `PLATFORM_SRC_REF`; the models
still match, so it fetches nothing again (not the 1.55 GB of search by image either), and the
container starts again. `db-downgrade 0010` removed the image index and the faces: search by image is
off for everyone afterwards, and whoever had faces on gets a new scan (see
[gezichten.md](gezichten.md), "Back to 0.8.0").

## Search by image

Search by image is in 0.8.1 and is on with the analysis on; per user it stays off until they switch it
on themselves. With the analysis off the app does not know it (every image route returns `501`, as in
0.8.0), and the web shows what 0.8.0 showed.

### The model on the LXC (`BEELD`)

Only with the analysis on (the default since 0.8.1): then `install.sh` sets `BEELD=aan` once in
`.env`, and after the app has started it fetches the model and converts it. That happens once: if the
model is already there and correct, a next run fetches nothing. With `ANALYSE=uit` or with
`BEELD=uit` it does nothing: no download, no conversion, no folder, no line.

1. First the space (`df`): in `MODELLEN_ROOT` the source and twice the result plus 100 MB (±2.44 GB),
   in `DATA_ROOT` 1 GB for the vectors and the cache. Too little: `Let op: te weinig ruimte in …`.
2. The five source files (±1.55 GB, `huggingface.co` at a fixed commit) into a root folder of their
   own `MODELLEN_ROOT/.beeld.XXXXXX/bron`, each with `--max-filesize` and then the size and sha256
   from `models.lock`.
3. The `analyse-omzetten` service (`docker compose --profile omzetten run --rm --no-deps -T
   analyse-omzetten`): uid 10004, without network, without key, without `analyse-run` and without
   `/models`; the source read-only, the output in an empty folder owned by 10004. A few minutes.
4. Root copies the five result files (never a symlink or anything other than a regular file) and
   checks every copy on size and sha256. Only then does the new folder replace
   `MODELLEN_ROOT/siglip2-b32-256` in one go (0755, the files 0644, owned by root), and the analyse
   container restarts (`--force-recreate`).
5. The source and the temporary folder are removed, also if something failed.

A failure is never fatal: `Zoeken op beeld: het model is niet geladen. De volgende run probeert het
opnieuw.`, and the rest (faces too) just works; the final text says how to retry. If the model is
already there and correct, the script says `Zoeken op beeld: het model staat er al (…)` and fetches
nothing. A symlink or anything other than a folder at the place of `siglip2-b32-256`, or a symlink at
the place of a file in it, is left alone.

Off: `curl … | BEELD=uit bash`. That goes into `.env` and stays: a next run without `BEELD` fetches
nothing either. A model already there stays (throw `MODELLEN_ROOT/siglip2-b32-256` away yourself if
you want the space back). On: `curl … | BEELD=aan bash`. Every user then switches search by image on
themselves under Account → Photos.

### The `beeld-model` CI job

The job fetches the real model (`google/siglip2-base-patch32-256`, ±1.55 GB) and the 120 photos of the
quality set, converts the model twice and runs the quality gates. It only runs:

- on a push or PR that changes `app/analyse/worker/omzetten/`, `app/analyse/tokenizer.py`,
  `app/analyse/onnxw.py` or `app/analyse/models.lock` (`git diff --name-only`), or what the job itself
  measures: `tools/beeld/`, the tests with marker `beeld_echt` and their lists in
  `api/tests/analyse/sets/` (`beeld_tokens.tsv`, `beeld_vragen.tsv`, `beeld.tsv` and
  `beeld_niet.tsv`; the paths are in `ci.yml`, in the step "Moet beeld-model draaien?");
- or if the PR text has a line `beeld-model: ja`.

There is no button to start it by hand. The model never comes from a cache: every run fetches the
source from huggingface.co. The 120 photos do, once `beeld.tsv` exists: a cache keyed on the sha256 of
`beeld.tsv`, because Wikimedia's robot policy asks for as few downloads as possible. `set` checks
every photo from the cache (size and sha256) and only fetches what is missing or wrong. Every photo
comes as a 1280 px wide thumbnail, not as the original; the job asks for JPEG (`Accept: image/jpeg`)
and checks the first bytes. It follows a redirect of a Commons request only to https on
commons.wikimedia.org, thumb.wikimedia.org or upload.wikimedia.org. It throttles itself: the Commons
API at most one request per 8 s without a contact in the User-Agent (one per second with one), thumb
and upload at most one per second each and on average at most 2.5 MB/s. After a 429 or 503 it never
retries earlier than Retry-After says; if that is more than 600 s, unreadable, or the wait no longer
fits in 900 s per step, it stops right away with an error that says so.

The `=== kort ===` block at the end of the log has one line per check: `BZ1` (reachability per host),
`BZ2` (time and maxrss of the conversions, and whether they give the same sha256 as `models.lock`),
`BZ3`, `BZ4`, `BZ6`, `BZ7` (the test results, `goed` or `FOUT`), `BZ4 set` (where the 120 photos came
from and the traffic with Commons per service: requests, 429s, whether there was a contact), any
shortage or rejection reasons for candidate photos, `BZ4 … (rapport)` lines (int8 versus fp32 reports
without a gate), `UITSLAG …` (why the job is red, if there is a proposal) and per pytest step the last
line. If the job does not run, the block says "beeld-model: draaien nee" with the reason. The full
report is attached to the run as the `beeld-model` artifact (`kort.txt`, `bz3.json`, `bz4.json`,
`bz4r.json`, `bz6.json`, `bz7.json`, the pytest output, the proposals and the converter logs). The
log also has, per chosen photo, the evidence why it was first or second choice (only ids and names
from the tool's fixed lists, never text from Commons).

### A contact in the User-Agent (`BEELD_CONTACT`, on in CI)

Without a contact the tool's User-Agent is generic: `beeld-model-meting/1.0 (CI van een zelf-gehost
fotoplatform)`, without person, e-mail or repository. Wikimedia counts such a client as unidentified:
10 API requests per minute, per IP. Then `set` asks the API at most once per 8 s. With contact details
in the User-Agent, as Wikimedia's User-Agent policy asks, the limit is 200 per minute; then the tool
asks the API at most once per second.

`tools/beeld/beeld_model.py` sends that contact along when the environment variable `BEELD_CONTACT` is
set, and only to Commons (the API, thumb.wikimedia.org and upload.wikimedia.org; never Hugging Face or
other hosts). Also after a redirect: the User-Agent is set again per hop, and the tool does not follow
a redirect of a Commons request to another host.

**Current state.** On 2026-11-15 it was approved that CI sends the link to the public repository as
contact to Wikimedia, and only that (no e-mail, no name). That is why `.github/workflows/ci.yml` sets it
in the `beeld-model` job on the two steps that ask Commons, `BZ1 bereik per host` and `BZ4 de 120 foto's
(beeld.tsv, of een voorstel uit Commons)`, each in its own `env:`:

```yaml
- name: BZ1 bereik per host
  if: steps.poort.outputs.draaien == 'ja'
  env:
    BEELD_CONTACT: ${{ github.server_url }}/${{ github.repository }}
  run: python3 -I ../tools/beeld/beeld_model.py bereik --werk "$WERK"
```

Not on the job: then it would be at the top of every step of the job in the log, and every step of
`beeld_model.py` would check it, so an error in it would also block `bron`, `vergelijk` and
`uitslag`. `test_alleen_bz1_en_bz4_set_geven_wikimedia_de_link_naar_het_repository` in
`api/tests/analyse/test_beeld_ci.py` requires exactly this: that value, on those two steps, nowhere
else (not on a job, not from a secret, not in `run` or `with`).

Rules for the value: an https:// URL or an e-mail address, printable ASCII only, without `;`, `(` or
`)`, at most 200 characters. Anything else gives an error at the start of the step (`FOUT set:
BEELD_CONTACT: …`, without the value), and then nothing is sent. Anything other than the link to the
repository (for example an e-mail address) needs new approval first, and then belongs in a secret,
not in `ci.yml`: `BEELD_CONTACT: ${{ secrets.BEELD_CONTACT }}`; the test above then deliberately
changes along.

The tool never writes the contact in the log or the report, only `contact: ja` or `contact: nee`; if
an error page repeats the User-Agent, it says `[contact]` there. GitHub itself does show the values
under `env:` at the top of those two steps in the log; for the link to a public repository that is no
problem. Switching off: remove the two lines again (and adapt the test); without `BEELD_CONTACT`, or
with an empty one, no contact goes along and `set` asks the API at most once per 8 s again.

### After the first run: pinning the lines

As long as `app/analyse/models.lock` has no SigLIP lines, or `api/tests/analyse/sets/beeld.tsv` is
missing, the job proposes them and is red with "models.lock mist de regels van SigLIP" and "beeld.tsv
ontbreekt". That is intended. The job never puts anything in the repo itself; a human does that, like
this. (Both are there now: the lines of `VERSIE` 3 in `c921c66`, `beeld.tsv` in `d1c29e0`. These steps
apply again after a new converter or a new set.)

1. Check in `=== kort ===` whether BZ1 could reach huggingface.co and Commons.
2. Check that BZ2 says "dezelfde sha256 voor alle 5 bestanden" (converting twice, and with `--fp32`)
   and that the maxrss of the two service-like conversions stayed under 1.5 GB. If not: pin nothing,
   check the converter first.
3. Download the `beeld-model` artifact. `voorstel-models.lock` has ten lines: five sources
   (`siglip2-b32-256/bron/<name>` with the URL at one fixed commit) and five results
   (`siglip2-b32-256/<name>` with url `-`). Check: the commit in the URLs is the same as in the block,
   `model.safetensors` is ±1.51 GB and `tokenizer.json` ±34.4 MB.
4. Go through `voorstel-beeld.tsv`: 120 photos (12 categories × 5, the 6 fixed photos of the
   combinations, 60 others), each with key, categories, licence (CC0 or public domain), sha256, bytes,
   the URL of the 1280 px wide thumbnail as the API gave it, and the original's file page on Commons
   (`bron`). Open the file pages; the log says per photo whether it was first or second choice and why.
   If a photo is wrong:
   1. put its `bron` with a reason in `api/tests/analyse/sets/beeld_niet.tsv`: `persoon` (a
      recognisable person is on it), `kunstwerk` (a painting, print, drawing, statue or museum object,
      while the category is the subject), `niet-zichtbaar` (the category, for `anders-*` the subject,
      cannot be seen) or `toont-categorie` (an `anders-*` that does show one of the twelve
      categories), and in `gezien` the key and the commit, like `stad-5 op 3a9b07d`;
   2. commit and push. The job runs again when `beeld_niet.tsv` changes, otherwise with
      `beeld-model: ja` in the PR text;
   3. the next proposal skips those photos and takes the next ones in the same order, with all the
      tool's checks. Go through it again, until no photo is wrong; then step 5. One round is one run
      of the job (about 5 minutes, of which about 3 for `set`).

   Only put a photo on the list for one of those four reasons, which you see on the photo and its
   page; never for a model score or a BZ4 result (`bz4.json` has no score per photo, and that stays
   so). Fixing a missing or wrong fact on Commons itself (adding depicts, marking as prominent) is
   allowed too; the next proposal reads it. A fixed photo of a combination (`<a>+<b>.jpg`) does not go
   on the list without discussion: there are few candidates for those, and a shortage makes `set` red.
   If photos drop out, the keys after them shift (`strand-3` can become `strand-2`); that is no
   problem.

   Only if there is no other way (a combination without another candidate): replace the line by hand
   with another Commons photo of the same key kind, category and licence. That bypasses the tool's
   checks (the licence from the data, the size, P180, the first choice), so check those yourself. The
   URL is that of its 1280 wide thumbnail: `thumburl` from
   `https://commons.wikimedia.org/w/api.php?action=query&prop=imageinfo&iiprop=url|size|mime&iiurlwidth=1280&titles=File:<name>`
   (a landscape photo must then be at least 320 px high). sha256 and bytes are those of exactly that
   file: fetch it once and compute them. The check refuses a thumbnail of another width. Leaving one
   out is not possible: the set check requires those counts (`beeld_model.py`, `lees_set`;
   `test_beeld_sets.py`).
5. Put in one commit:
   - the ten lines below the face lines in `app/analyse/models.lock`, with a comment above them (the
     commit, Apache-2.0, the licence in `licenties/`);
   - `voorstel-beeld.tsv` as `api/tests/analyse/sets/beeld.tsv`;
   - the new exact list in `api/tests/analyse/test_models_lock.py`.
6. Push. The job then runs again (the lock changed), now strict: another sha256 or size is red. Green
   means BZ2 and BZ4 passed. [Done: the lines of `VERSIE` 3 and `beeld.tsv` are there since `dc5dfe5`,
   and the job was fully green there. Search by image was released in 0.8.1.]

Take the lines of `beeld.int8.onnx`, `tekst.int8.onnx` and `meta.json` from a run on a commit with
`VERSIE` 3 (after `011bf2d`). Those of earlier runs (`VERSIE` 2) no longer apply: per-token
quantisation gives other int8 bytes and another `meta.json`. The sources, `tokenizer.bin` and the
licence did not change.

**If a photo of `beeld.tsv` no longer matches later** ("FOUT set: kat-2.jpg: sha256 …, verwacht …"),
Wikimedia probably regenerated that thumbnail, with other bytes. As long as the CI cache has the first
good copy, the job does not notice; only once that cache is gone. Fetch the thumbnail (the URL in that
line) once, check that it is the same photo, and put the new sha256 and size in that line of
`beeld.tsv`, in a commit of its own. If it is another photo, replace the line by hand as at the end of
step 4. The same if a fixed photo turns out wrong later: if you put its `bron` in `beeld_niet.tsv`,
`set` stops with `FOUT set: beeld.tsv: regel … (<sleutel>) staat in beeld_niet.tsv regel …
(<reden>); …` until that line of `beeld.tsv` is replaced.

Note for step 5 (for a next `VERSIE`): the lines belong in `models.lock` together with the `BEELD` step
of `install.sh`. Without that step nobody does the conversion, and `/beheer` says models are missing
(`models_missing`; faces do work). `beeld_model.py uitslag` says so too.

### Running the converter by hand (only for testing)

In the repo, with the analysis extra (`UV_PROJECT_ENVIRONMENT=.venv-analyse uv sync --frozen --extra
analyse`), and a folder with the five source files:

```bash
cd api
BOOT="import runpy,sys;sys.path.insert(0,sys.argv.pop(1));runpy.run_module('app.analyse.worker.omzetten.siglip',run_name='__main__',alter_sys=True)"
UV_PROJECT_ENVIRONMENT=.venv-analyse uv run --no-sync python -I -c "$BOOT" "$PWD" --bron /path/to/source --uit /empty/folder
```

That is the same command line as that of the `analyse-omzetten` service (`OMZET_BOOT`) and of the
job.

stdout gets the lines for `models.lock`, stderr the progress, the time and maxrss. Code 2 with one
sentence is a source or folder that is wrong (the output folder stays empty); code 1 is an error in
the converter.

Since `VERSIE` 3 the int8 graphs are per token: every Linear of both towers, the MAP head too, is
`MatMulInteger` with the input in uint8 per row (max |x| / 127, zero point 128) and the weight in int8
per column (|q| ≤ 64); the text embedding stays int8 per row. `meta.json` says `"omzetter": 3` and
describes that under `int8`. The `VERSIE` 2 form (per tensor, `DynamicQuantizeMatMul`) is only an
option in the code (`per_token=False`), for the report; the command line does not know it.

### The search-by-image status (`beeld-status`)

```bash
dc exec -T platform python -m app.cli beeld-status
```

This is what it looks like when everything is fine (the numbers and times are an example, not a
measurement):

```
analyse: ok
model: ok
beheerder: aan
foto's met een vector: 4210 van 4213
mislukt (no_preview): 3
ruimte: database 6467584 B, cache 6471680 B, modellen 399569024 B
bench (2026-11-20T10:12:03+00:00): p95 61 ms, 1490 foto's per minuut
kwaliteit (2026-11-20T10:20:41+00:00): ok
```

- `analyse`: the container's status, like `analyse-status` (`ok`, `down (…)`, `models_missing`).
- `model`: `ok` if the container knows the image commands and the model matches `models.lock`;
  otherwise `missing` (the script fetches it on the next run; see "The model on the LXC").
- `beheerder`: whether search by image is on for everyone (the button on `/beheer`).
- `foto's met een vector`: how many photos of users with search by image on have been looked at.
  Failed per code below it; `no_preview` is a photo without a preview.
- `ruimte`: the vectors in the database, the per-owner files in the cache, and the models.
- `bench` and `kwaliteit` only if `beeld-bench` or `beeld-kwaliteit` has run.

Only numbers and words from the app; never a vector, a query or a file name. With the analysis off it
says one line on stderr (`Zoeken op beeld staat uit: de analyse staat uit (ANALYSE).`) and the code is
1.

### The block on `/beheer`

`/beheer` → "Search and photos" → "Search by image" shows the same as `beeld-status`, plus the last
hour: how many queries, the p95, and how often the app fell back to normal search (too slow, no
container, no model). Three buttons:

- **Switch off for everyone** / **Switch on for everyone**: off immediately gives everyone the message
  "Search by image is off for this platform."; the vectors stay, so on works again right away.
- **Recalculate**: all vectors again, as a background job (after a new model the app does that
  itself).
- **Erase image index**, with a confirmation: all vectors, the per-owner files and the container's
  memory go. Whoever has search by image on then gets the message that their photos are still being
  looked at, and the app starts over. That costs about two core hours per 100,000 photos.

Every user switches search by image on themselves under Account → Photos (off by default). Off erases
what is stored only for that user, also in the container's memory. The vectors do not go into the
platform's backup; a snapshot you make of `/data` yourself (ZFS, restic) does have them, until you
throw it away.

### `beeld-bench` on the LXC

How fast is search by image on this CPU? After installation, with the analysis and `BEELD` on and the
model loaded (`beeld-status` says `model: ok`):

```bash
dc exec -T platform python -m app.cli beeld-bench
```

It computes on the container itself, with its own numbers: how many photos per minute `embed_image`
manages (64 fake previews in batches of 16), and the p95 of 40 queries with fixed words over a file of
100,000 random vectors in a temporary folder (removed afterwards, also from the container). A few
minutes. `--fotos`, `--vragen` and `--embed` change the counts.

```
beeld-bench: p95 <ms> ms over 40 vragen en 100000 foto's; <aantal> foto's per minuut
```

The result then shows on `/beheer` (line `beeld-bench`) and in `beeld-status`; the file is
`/data/cache/beeld-bench.json`. The gate: p95 ≤ 250 ms and ≥ 500 photos per minute. If the CPU does not
reach 250 ms, the 800 ms clock catches it: the user then gets the results of normal search with the
message that it took too long, and `/beheer` counts that under "too slow". Tell the developer, with the
`beeld-bench` line.

### `beeld-kwaliteit --personen` on the LXC

Does "More like this" on a portrait find the same person again? Only with faces and people you
confirmed yourself:

```bash
dc exec -T platform python -m app.cli beeld-kwaliteit --personen --eigenaar <e-mail address>
```

Without `--eigenaar` it takes the first user. For every photo of a confirmed person with at least two
photos it asks "More like this", and counts how often another photo of the same person is in the top 5,
against what you would expect by chance:

```
beeld-kwaliteit --personen: <personen> personen, <vragen> vragen; dezelfde persoon in de top 5: <deel>, bij toeval <deel> (boven toeval)
```

(or `niet boven toeval`).

Only numbers: no name, no photo and no vector, and nothing leaves the LXC. The result then shows on
`/beheer` (line `beeld-kwaliteit`: "fine" if it is above chance) and in
`/data/cache/beeld-kwaliteit.json`. Tell the developer the line (only the numbers). Above chance the
following rule applies: "More like this" then returns nothing on a photo with a found face, and the
same rules apply to images as to faces. That rule is not built yet; it is a decision after this
measurement. Until then search by image stays off by default per user.

Without `--personen` the command says that the quality gate with the fixed set runs in the
`beeld-model` CI job, with code 2. No confirmed person with two photos: one line on stderr, code 1.

## Not there yet

- measurements that can only be done on a real LXC: `beeld-bench` and `beeld-kwaliteit --personen`
  (above), `analyse-bench` and `analyse-kwaliteit` ([gezichten.md](gezichten.md)), and the container's
  memory under the real limit (above, "Memory on the LXC").
