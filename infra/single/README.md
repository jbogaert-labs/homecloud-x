# First version on one node

No cluster, no SSH and no Ansible: everything happens in the console of one Debian or Ubuntu
container. The platform runs in it as one Docker container (API and web app together, database
and files in `/tank/platform`). The 3-node cluster (`infra/ansible`) comes later; the data moves
along.

## Container in Proxmox

- Debian 13 template, **Unprivileged** on
- Without optional parts (`OFFICE=uit ANALYSE=uit`): minimum 2 cores, 2 GB RAM (for the build on
  the first install), root disk 10 GB + your files; recommended 4 cores, 4 GB, 20 GB + your files.
  With everything (office, media worker, faces): minimum 2 cores, 4 GB, 30 GB; recommended 4
  cores, 8 GB, 50 GB + your files. Swap 0. Measured at rest: ±400 MB RAM and 2.5 GB disk without
  optional parts (see the requirements in `docs/install.md`).
- Mount point `/tank` of 700 GB on your ZFS storage (optional; without it the data goes on the
  root disk, in `/opt/platform/data/platform`: read that path wherever `/tank/platform` appears
  below. The script sets the folder as `DATA_ROOT` in `/opt/platform/.env`)
- Options → Features: **nesting** and **keyctl** on
- Static IP

## Installing

In Proxmox, open the **Console** of the container, log in as root and paste:

```bash
apt update && apt install -y curl
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/main/infra/single/install.sh | bash
```

The script installs Docker, builds the platform and starts it on port 80, with office (OnlyOffice
Docs, see Office below) as a second container next to it and the media worker (ffmpeg, see Media
below) as a third. Then open `http://<ip-of-the-container>` in your browser: on the first visit
you create the admin account with the one-time setup code the script shows at the end (also in
`docker compose logs platform`) and switch on 2FA right away (required; keep an authenticator app
such as Aegis or Google Authenticator at hand). Do this before you open the port in your router,
otherwise someone else may beat you to it.

You can pick another port on the first install with `curl … | PORT=8080 bash` (the command above,
with `PORT=8080` before `bash`), or later in `/opt/platform/.env` (then run the script again).

## Updating to 0.8.1 (faces and image search)

Version 0.8.1 adds two things that compute on this server itself, without internet:

- **faces**: the platform finds faces in your photos and suggests who it is ("Is this Eva?").
  Nothing is confirmed automatically;
- **image search**: you find photos by what is in them ("dog on the beach"), or starting from a
  photo of your own with **Meer zoals deze** (More like this).

Like 0.8.0, 0.8.1 is on the branch `claude/stappenplan-uitwerken-lu4uv3`, not on `main`. So you
update with the same command as for 0.8.0 (the explanation of the address and `PLATFORM_BRANCH`
is there, below):

```bash
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/claude/stappenplan-uitwerken-lu4uv3/infra/single/install.sh | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 bash
```

What happens when updating from 0.8.0 to 0.8.1 (if you still run 0.7.1 or older, what 0.8.0
brought comes along in the same run; see "Updating to 0.8.0" below):

- **the analysis is switched on.** `/opt/platform/.env` gets `ANALYSE=aan`, once its own key
  `ANALYSE_WORKER_KEY`, `MODELLEN_ROOT=/opt/platform/modellen`,
  `SLEUTELS_ROOT=/opt/platform/sleutels/gezichten` and `BEELD=aan`. A line that is already there
  stays as it is;
- it fetches the two face models (±39 MB, sha256 verified) and puts their licences next to them.
  If there is less than 105 MB free in `/tank/platform`, it says
  `Let op: weinig ruimte in … voor de gezichten …` and simply carries on;
- it makes the usual safety copy of the database, builds the new platform and starts it. Coming
  from 0.8.0 at `59e0250`, the database gets migrations 0011 and 0012 at start (seconds; the
  tables for faces and image search);
- then it fetches the source of the image search model **once** (Google's SigLIP 2, ±1.55 GB,
  sha256 verified). It converts it in a separate container without network (`analyse-omzetten`)
  and throws the source away. The model itself is ±400 MB, in
  `/opt/platform/modellen/siglip2-b32-256`. That needs ±2.5 GB free in `/opt/platform` and 1 GB in
  `/tank/platform`. A later run fetches nothing: if the model is there with the right sha256, the
  script does nothing. Only after a failed conversion does it try again;
- it starts the container `platform-analyse-1`: without network, read-only, with at most 3 GB of
  memory and 1 core;
- if a download, the conversion or the start fails, the script says `Let op: …` and the platform
  keeps working. The next run tries again;
- the final text says `Gezichten (de container analyse): aan; elke gebruiker zet het zelf aan
  (Account → Foto's).` and `Zoeken op beeld: het model staat klaar; elke gebruiker zet het zelf
  aan.`, each with the command to switch it off.

**After that it is still off for every user.** Nobody sees anything new until they switch it on
themselves under Account → Foto's: **Gezichten herkennen in mijn foto's** (recognise faces in my
photos; first a text explains what that means) and **Zoeken op beeld** (image search). The
container then only processes that user's photos in the background. On `/beheer` → **Zoeken en
foto's** (Alt+9) you find the status and the buttons: under faces **Gezichtsherkenning toestaan**,
under image search **Zet uit voor iedereen**, **Beeldindex wissen** and **Opnieuw berekenen**. If
you use the platform for people other than your household, first read
`docs/runbooks/gezichten.md`, "The law (GDPR)".

**Rather not.** Without the analysis: `… | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3
ANALYSE=uit bash`. `ANALYSE=uit` then goes into `.env`, and a later run without `ANALYSE` keeps it
off too: no download, no container, and otherwise the script does what 0.8.0 did. Only image
search off (no 1.55 GB download): `… | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3
BEELD=uit bash`. That also stays in `.env`; a model that is already there stays. More about the
container, every message and what lives in which folder: "Faces and image search: the analysis
container" below, and `docs/runbooks/analyse.md`.

**Back to 0.8.0** also works with the analysis on: see below, under 0.8.0.

## Updating to 0.8.0 (search and photos)

Version 0.8.0 brings search in the content of documents, also of scans with OCR (text
recognition: the platform gets the letters out of an image), place names and a map, duplicate
files, people you tag yourself, memories and smart albums. Recognising faces automatically and
searching by what is in a photo came with 0.8.1 (above). 0.8.0 and 0.8.1 are not on `main`, but on
the branch `claude/stappenplan-uitwerken-lu4uv3`. Until they are on `main`, you update like this
(and this applies to every other `curl … | bash` command below too):

```bash
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/claude/stappenplan-uitwerken-lu4uv3/infra/single/install.sh | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 bash
```

The address picks the script and `PLATFORM_BRANCH` the code it fetches; leave neither out.
Without `PLATFORM_BRANCH` the script fetches `main`, where there is nothing yet; then just run it
again with `PLATFORM_BRANCH`. The script's final text gives the commands with the address and
`PLATFORM_BRANCH` of the branch you ran it with; you can copy those. The **Office** tab on
`/beheer` always gives the commands for `main`: put the same address and `PLATFORM_BRANCH=…` in
there for now. Adding a setting works the same way:
`… | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 OFFICE=uit bash`.

What happens when updating from 0.7.1 to 0.8.0, in this order (if you still run 0.7.0 or older,
also see "From 0.7.0 or 0.6.0" below):

- `PLAATSEN=aan` goes into `/opt/platform/.env`, if it is not there yet. Then the script fetches
  two sources into `/tank/platform/geo` (±16 MB: the Natural Earth countries and the GeoNames
  places, each with a fixed sha256). At start the app builds `places.sqlite` from them (±1
  minute). If fetching fails, the script says `Plaatsnamen: niet geladen` and simply carries on;
  the next run tries again. Rather without place names:
  `… | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 PLAATSEN=uit bash`;
- it has open documents saved and then makes a **safety copy** of the database, while the old app
  is still running: `/tank/platform/backup/platform-0009-<tijd>.db`, without `/tank`
  `/opt/platform/data/platform/backup/platform-0009-<tijd>.db` (mode 600). If that fails, the
  script stops there: nothing has changed yet, and the app keeps running as it did;
- it builds the new platform and starts it; at start the database gets migrations 0010 to 0012
  (seconds; 0011 and 0012 are the tables for faces and image search of 0.8.1, above). Searching by
  name works right away. The content of documents, the places and the hashes of photos come in
  the background (for 20,000 documents and 55,000 photos ±15–20 minutes of work for one core,
  estimated); the status is on `/beheer` → **Zoeken en foto's**. OCR then also reads scanned
  pages in PDFs in the background, after the text; that is slower (see `docs/runbooks/zoeken.md`)
  and can be switched off on the same tab (**OCR uitzetten**);
- the final text says so, with the state of the place names and where the safety copy is.

Then, on `/beheer` → **Zoeken en foto's** (Alt+9): the search engine (`FTS5 (snel)`, or
`LIKE (langzamer)` during a rebuild), how many files have been read, what failed, and the buttons
**Index herbouwen**, **Mislukte opnieuw** and **Achtergrondwerk pauzeren**. How fast search is on
your machine is measured by `dc exec -T platform python -m app.cli bench --los` (a few minutes,
±1.1 GB temporarily in `/tank/platform/cache`); the result then shows on the same tab, under
**Zoekbench**.

Per schema version the newest copy stays; the 0.7.1 copy (`platform-0009-…`) therefore never
goes away through a later update. The copy has no faces and no images (the app computes those
again after restoring), but otherwise the whole database: protect it as well as the `.env`. How
to restore it, rebuild the index and measure search: `docs/runbooks/zoeken.md`.

**Back to 0.8.1 from `ae163ac`.** If 0.8.2 does not work well, go back here first: everything of
0.8.1 stays, also with the analysis on. These are the commands, in this order and with the full
commit of 0.8.1 (`dc` from Handy commands below; the explanation per step is in
`docs/runbooks/zoeken.md`, "Back to 0.8.1 from `ae163ac`"):

```bash
git -C /opt/platform/src fetch -q origin
git -C /opt/platform/src cat-file -e 'ae163ac69470343de7bc8d876db1a48e7da9331e^{commit}' && echo "ok: 0.8.1 is there"
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/ae163ac69470343de7bc8d876db1a48e7da9331e/infra/single/install.sh -o /root/platform-install-0.8.1.sh && echo "ok: the script is there"
dc stop platform media
dc run --rm --no-deps platform python -m app.cli db-backup
dc run --rm --no-deps platform python -m app.cli db-downgrade 0012
PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 PLATFORM_SRC_REF=ae163ac69470343de7bc8d876db1a48e7da9331e bash < /root/platform-install-0.8.1.sh
```

If the second and third lines don't both say "ok", stop. `db-backup` first makes a fresh copy
(`platform-0084-<tijd>.db`). `db-downgrade` lists what goes away (comments, passkeys, calendars
and address books, the Torrents page, live TV, all sport activities, the per-library copies
choice, the account reset log and the followed films and series of 0.8.3; on SQLite 0013 and 0014
do nothing) and asks for "ja". If it ends with `De WAL is niet leeg` (exit code 3), run
`dc run --rm --no-deps platform python -m app.cli db-checkpoint` until it says `De WAL is leeg.`
Forward again: the branch command below, without `PLATFORM_SRC_REF`.

**Back to 0.8.0 from `59e0250`.** If 0.8.1 does not work well, go back here first and not to
0.7.1: everything of 0.8.0 stays. This also works with the analysis on. These are the commands,
in this order and with the full commit of 0.8.0 (`dc` from Handy commands below; the explanation
per step is in `docs/runbooks/zoeken.md`, "Back to 0.8.0 from `59e0250`"):

```bash
git -C /opt/platform/src fetch -q origin
git -C /opt/platform/src cat-file -e '59e0250ba63d31c41b92f7ec8430446810db8a74^{commit}' && echo "ok: 0.8.0 is there"
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/59e0250ba63d31c41b92f7ec8430446810db8a74/infra/single/install.sh -o /root/platform-install-0.8.0.sh && echo "ok: the script is there"
dc stop platform media
dc run --rm --no-deps platform python -m app.cli db-backup
dc run --rm --no-deps platform python -m app.cli db-downgrade 0010
PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 PLATFORM_SRC_REF=59e0250ba63d31c41b92f7ec8430446810db8a74 bash < /root/platform-install-0.8.0.sh
```

If the second and third lines don't both say "ok", stop. `db-backup` first makes a fresh copy
(`platform-0084-<tijd>.db`). `db-downgrade` lists what goes away (comments, passkeys, calendars and
address books, the Torrents page, app passwords, live TV, Sport, what 0.8.3 added, the image
index, the faces and who uploaded which file; if the analysis was never on, only that last one)
and asks for "ja". If it ends with `De WAL is niet leeg` (exit code 3), run
`dc run --rm --no-deps platform python -m app.cli db-checkpoint` until it says `De WAL is leeg.`
Forward again: the branch command below, without `PLATFORM_SRC_REF`.

What is left of 0.8.1. The 0.8.0 script does not know the analysis: it removes the container
`platform-analyse-1` when the platform starts. The lines `ANALYSE`, `ANALYSE_WORKER_KEY`,
`MODELLEN_ROOT`, `SLEUTELS_ROOT` and `BEELD` stay in `.env`, and so do the folders
`/opt/platform/modellen` and `/opt/platform/sleutels/gezichten`; 0.8.0 does nothing with them. If
you want the keys gone, delete that folder (what that means: `docs/runbooks/gezichten.md`).
Forward to 0.8.1 again: the models are not fetched again, because they are there with the right
sha256. Image search is then off for everyone again, and the faces found are gone (people you
named or confirmed yourself stay). Whoever had faces on gets a new scan.

**Back to 0.7.1.** Only if 0.8.0 does not work well. These are the commands, in this order and
with the full commit of 0.7.1 (`dc` from Handy commands below; the explanation per step is in
`docs/runbooks/zoeken.md`, "Back to 0.7.1"):

```bash
git -C /opt/platform/src fetch -q origin
git -C /opt/platform/src cat-file -e '80d5bb8ce9cd937534f06a5bc5e4f54ec8509ad1^{commit}' && echo "ok: 0.7.1 is there"
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/80d5bb8ce9cd937534f06a5bc5e4f54ec8509ad1/infra/single/install.sh -o /root/platform-install-0.7.1.sh && echo "ok: the script is there"
dc stop platform media
dc run --rm --no-deps platform python -m app.cli db-backup
dc run --rm --no-deps platform python -m app.cli db-downgrade 0009
PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 PLATFORM_SRC_REF=80d5bb8ce9cd937534f06a5bc5e4f54ec8509ad1 bash < /root/platform-install-0.7.1.sh
```

If the second and third lines don't both say "ok", stop: the rest only once the commit and the
script are there. The script comes from the 0.7.1 commit itself, not from the branch: that way
the old script runs with the old image. `db-backup` first makes a fresh copy of the database as it
is now (`platform-0084-<tijd>.db`). `db-downgrade` lists what goes away (comments, passkeys,
calendars and address books, the Torrents page, app passwords, live TV, Sport, what 0.8.3 added,
the image index, the faces, who uploaded which file, the search index, the places of photos, the
hashes for duplicates, the people you named by hand and the rules of smart albums) and asks for
"ja"; files, shares and albums stay. If the downgrade fails, restore that fresh copy and stay on
0.8.0 (`docs/runbooks/zoeken.md`). Forward again: the branch command, without `PLATFORM_SRC_REF`:

```bash
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/claude/stappenplan-uitwerken-lu4uv3/infra/single/install.sh | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 bash
```

## From 0.7.0 or 0.6.0: sharing, photos and media (0.7.1 and 0.7.0)

If you still run 0.7.0 or 0.6.0, what 0.7.1 and 0.7.0 brought comes along in the same run, with
the command above under 0.8.0.

What happens when updating from 0.7.0 to 0.7.1:

- the script has open documents saved, builds the new platform and starts it; at start the
  database gets two indexes (migration 0009); `.env`, office and media stay as they were;
- **sharing**: picking no longer shares right away. You first pick who, then the permissions
  ("Kan bekijken" or "Kan bewerken"), and only **Delen** shares; closing with someone on the list
  asks first;
- **photos**: every photo gets a thumbnail, also HEIC, RAW, TIFF, PSD and JPEG 2000 (or counts as
  "zonder preview" on `/beheer`); first the thumbnails, then the large versions, and what someone
  is looking at goes first. `/beheer` → **Taken** has a status line **Foto's en video's** with
  **Alles nalopen** (also `dc exec -T platform python -m app.cli previews-recheck`);
- back to 0.7.0: the schema first to 0008, with the app stopped (`docs/fotos-indexeren.md`,
  "Database: migration 0009").

What happens when updating from 0.6.0 to 0.7.0 (from 0.6.0, 0.8.0 comes in the same run):

- the script has open documents saved, builds the new platform and starts it; at start the
  database moves to the new schema by itself;
- **media is on afterwards**: `MEDIA_SANDBOX=aan`, `MAX_UPLOAD_BYTES` (50 GB) and
  `MEDIA_WORKER_KEY` go into `/opt/platform/.env` (mode 600), the folders `/tank/platform/media`
  and `/tank/platform/import` are added, and the media worker starts as container
  `platform-media-1` after the app, from the same image (nothing extra is fetched). The final text
  says `Media: aan (afgeschermd).`, or why not; if something with media fails, the script does not
  stop and the rest keeps working;
- **media does nothing with your files** until you use it yourself: no library, no import, no
  TMDB key, and MusicBrainz is off;
- afterwards **Media** and **Muziek** are in the menu, and `/beheer` has the **Media** tab (Alt+8).
  A folder becomes a library with **Als bibliotheek gebruiken**; an existing collection comes in
  with the import (see Media below). The media worker now makes the video thumbnails;
- office stays as it was (on or off), as do login, 2FA, your files and their versions. Rather
  without media: `/beheer` → Media → Instellingen → untick **Media aan**. Back to 0.6.0: see Media
  below ("Back to 0.6.0");
- afterwards once on the LXC: the status, the measurement, the load test and a film on phone and
  laptop (the commands are in `docs/runbooks/media.md`).

## From 0.5.0: office is added (0.6.0)

If you still run 0.5.0, office comes along in the same run, with the command above.

Before updating, check once whether Docker in the container can handle office (one command, in
`docs/runbooks/office.md`, "Before updating to 0.6.0").

What happens when updating from 0.5.0 to 0.6.0:

- the script has open work saved (in 0.5.0 there is none yet), builds the new platform and starts
  it; at start the database moves to the new schema by itself;
- **office is on afterwards**: `OFFICE=aan` and two new secrets go into `/opt/platform/.env` (mode
  600), the OnlyOffice image is fetched (±1 GB, first from Docker Hub, otherwise from
  `mirror.gcr.io`; the script wants 8 GB free) and starts as a second container. Rather not: put
  `OFFICE=uit` before it; the platform then works exactly like 0.5.0, and you can switch it on
  later with `OFFICE=aan`;
- after 2 to 3 minutes (the OnlyOffice fonts; meanwhile `/beheer` says "Start op…") you can edit:
  **Bewerken** on docx, xlsx and pptx, **Nieuw** → Document, Werkblad or Presentatie, PDF previews
  with formatting, **Downloaden als PDF**, and the **Office** tab on `/beheer`;
- existing office documents up to 20 MB get a PDF preview in the background, one by one;
  OnlyOffice is busy for a while then (a larger document gets one when someone asks for it);
- login, 2FA, your files and their versions stay the same. Back to 0.5.0: preferably switch office
  off; otherwise the steps in the runbook ("Rolling back the app").

## Making it reachable from outside (HTTPS)

1. Point your domain (e.g. `app.example.com`) with an A record at your public IP address and
   forward ports **80 and 443** in your router to the container: public 80 to the container's
   `PORT` and public 443 to its `HTTPS_PORT` (by default also 80 and 443; see
   `/opt/platform/.env`). The install script gives the right ports at the end.
2. On `/beheer`, fill in the domain under **HTTPS** and click Save.

Outside it really has to be ports 80 and 443, even if you use other ports in the container: Let's
Encrypt always checks the domain via port 80, and the redirect from `http://` to `https://` goes
to the domain without a port number, so to 443.

The platform then requests a certificate from Let's Encrypt itself and renews it in time; nothing
needs a restart. If it fails, `/beheer` says why (usually DNS or the router) and the platform
tries again later by itself. If the https port does not open (for example because another program
uses it), http keeps working and `/beheer` says that too. With **Testmodus** you try the Let's
Encrypt staging environment first; browsers don't trust that certificate, but you don't run into
the rate limits.

Once https works, `http://<domain>` goes to `https://` by itself. Via the IP address in your LAN,
http keeps working.

### Behind a reverse proxy (Nginx Proxy Manager)

If a reverse proxy such as Nginx Proxy Manager (NPM) handles the certificate, leave the HTTPS field
on `/beheer` empty. From 0.8.2:

1. Put the proxy's address in `/opt/platform/.env`, for example `TRUSTED_PROXIES=192.168.1.2`. A
   network is allowed too (`192.168.1.0/24`), several addresses with commas. Then
   `docker compose up -d` in `/opt/platform`.
2. In NPM, create a Proxy Host to `http://<IP of the container>:<PORT>`. Switch on **Websockets
   Support**: the office editor uses a WebSocket. Put the certificate on the SSL tab.

Only from those addresses does the platform believe `X-Forwarded-For` and `X-Forwarded-Proto`.
Then the user's IP (limits and log) and https (cookies, addresses and the office WebSocket) are
right. `*` is not allowed: then any device could claim its own IP. Empty is the default: no proxy,
and those headers never count.

## What runs

Without `/tank`, whatever is in `/tank/platform` here lives in `/opt/platform/data/platform`
(`DATA_ROOT` in `/opt/platform/.env`).

| Part | Where |
|-----------|------|
| Platform (web app and API) | the container's `PORT` (http, default 80) and `HTTPS_PORT` (https, default 443), 8080 and 8443 inside Docker |
| Database (SQLite) | `/tank/platform/platform.db` |
| Files | `/tank/platform/blobs`, stored by content and deduplicated |
| Uploads in progress | `/tank/platform/uploads` |
| Certificates | `/tank/platform/tls` |
| Settings | `/opt/platform/.env` |
| Office (OnlyOffice Docs) | the container `platform-office-1`, without its own port: only the platform talks to it, over the internal network `platform_office` |
| PDF previews of documents | `/tank/platform/office` |
| Office data | the Docker volumes `platform_office-lib`, `platform_office-data`, `platform_office-logs` and `platform_office-fonts` (not in `/tank`) |
| Office settings | `/opt/platform/.env`: `OFFICE`, `OFFICE_JWT_SECRET`, `OFFICE_LINK_SECRET` and optionally `OFFICE_IMAGE` (the pin) |
| Media worker (ffmpeg) | the container `platform-media-1`, without network and without your files: it only gets what the app gives it, over the socket in the Docker volume `platform_media-run` |
| Media cache | `/tank/platform/media` (by default at most 20 GB) |
| Import | `/tank/platform/import`, in the app `/data/import` |
| Media settings | `/opt/platform/.env`: `MEDIA_SANDBOX`, `MAX_UPLOAD_BYTES` and `MEDIA_WORKER_KEY`; the rest on `/beheer` → Media |
| Safety copies of the database | `/tank/platform/backup` (mode 700): one before every update, `platform-<schema version>-<time>.db` (mode 600), without faces and images; per schema version the newest stays |
| Place names and countries | `/tank/platform/geo`: the two sources and `places.sqlite` |
| Search settings | `/opt/platform/.env`: `PLAATSEN`; the rest on `/beheer` → Zoeken en foto's |
| Analysis (faces and image search; on by default since 0.8.1) | the container `platform-analyse-1` (not with `ANALYSE=uit`), without network and without your files; per job it only gets a preview from the app, over the socket in the Docker volume `platform_analyse-run` |
| Analysis models | `/opt/platform/modellen` (`MODELLEN_ROOT`, owned by root, read-only in the container), with their licences next to them |
| Face keys | `/opt/platform/sleutels/gezichten` (`SLEUTELS_ROOT`, mode 700, owned by the app), deliberately not in `/tank` |
| Analysis settings | `/opt/platform/.env`: `ANALYSE`, `ANALYSE_WORKER_KEY`, `MODELLEN_ROOT`, `SLEUTELS_ROOT` and `BEELD` (the last four only if the analysis was ever on); the rest on `/beheer` → Zoeken en foto's |

Updating: run the install script again (with the branch: see above). It first has open documents
saved, makes a safety copy of the database (from 0.8.0), then replaces the platform and only after
that updates the media worker and office. If you had already installed the first version with
Traefik, PostgreSQL and SeaweedFS, the script cleans up those containers; you may remove the old
folders `/tank/postgres`, `/tank/seaweedfs` and `/tank/traefik` afterwards.

Handy commands. First paste this into the console (or put it in `/root/.bashrc`); `dc` is then
`docker compose` with exactly the files the install script uses:

```bash
dc() {
  local d=/opt/platform/src/infra/single
  local f=(-f "$d/compose.yaml")
  local limits
  limits=$(docker info --format '{{.MemoryLimit}} {{.CPUCfsQuota}}')
  if docker container inspect platform-office-1 >/dev/null 2>&1; then
    f+=(-f "$d/compose.office.yaml")
    if [ "$limits" = "true true" ]; then
      f+=(-f "$d/compose.office-limits.yaml")
    fi
  fi
  if docker container inspect platform-media-1 >/dev/null 2>&1; then
    f+=(-f "$d/compose.media.yaml")
    if [ "$limits" = "true true" ]; then
      f+=(-f "$d/compose.media-limits.yaml")
    fi
  elif [ -f "$d/compose.media-local.yaml" ] && grep -qx 'MEDIA_SANDBOX=uit' /opt/platform/.env; then
    f+=(-f "$d/compose.media-local.yaml")
  fi
  if docker container inspect platform-analyse-1 >/dev/null 2>&1; then
    f+=(-f "$d/compose.analyse.yaml")
    if [ "$limits" = "true true" ]; then
      f+=(-f "$d/compose.analyse-limits.yaml")
    fi
  fi
  if docker container inspect platform-qbittorrent-1 >/dev/null 2>&1; then
    f+=(-f "$d/compose.arr.yaml")
  fi
  if docker container inspect platform-youtube-1 >/dev/null 2>&1; then
    f+=(-f "$d/compose.youtube.yaml")
  fi
  docker compose --project-directory "$d" --env-file /opt/platform/.env "${f[@]}" "$@"
}
```

```bash
dc ps
dc logs -f platform
dc logs --tail 100 office
dc logs --tail 100 media
dc exec -T platform python -m app.cli media-status --sessions
dc logs --tail 100 analyse
dc exec -T platform python -m app.cli analyse-status
```

Changing something (on, off, updating, restarting) is done with the install script, not with
`docker compose up` or `down`. Above all never `docker compose up -d` with only `compose.yaml`:
then the platform starts without the office and media settings (no editor and no worker any
more) and DS and the worker keep running on their own. Then simply run the install script again;
that puts it right. Never `dc exec media` or `dc exec analyse` without `env -i` (see
`docs/runbooks/media.md` and `docs/runbooks/analyse.md`).

## Office: editing documents in the browser

With office you open Word, Excel and PowerPoint files (and the ODF variants) in the browser, also
with several people at once, and they get a PDF preview. It is OnlyOffice Docs (the "DS") in a
second container next to the platform. DS has no port of its own and no way out to the internet:
only the platform talks to it, and the browser reaches it through the platform, so via the same
ports 80 and 443.

**What it costs.** The image is ±3.1 GB. During an update the old and the new one sit side by side
for a while; that is why the script wants at least 8 GB free for Docker when it has to fetch an
image. DS gets at most 2 GB of memory and 2 cores, if the container's kernel can set those limits
(otherwise without a limit). In the trial the peak was 894 MB. After every start DS builds its
fonts for 2 to 5 minutes; it is busy for a while then.

**On and off.** Office is on by default (`OFFICE=aan` in `/opt/platform/.env`). Switching it off:

```bash
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/main/infra/single/install.sh | OFFICE=uit bash
```

The script first has open documents saved and then removes the DS container. The platform keeps
working without the editor: no Bewerken button, previews as before. The DS volumes stay. Switching
it back on: the same command with `OFFICE=aan`.

If fetching the image fails (Docker Hub and `mirror.gcr.io` both unreachable), or DS does not
start afterwards, nothing breaks: if a DS is already running, it stays on its version; otherwise
the platform starts without an editor and the script says so. Run it again later.

**Where the data is.** The documents themselves are simply in the platform (`/tank/platform`):
whatever you save in the editor goes into the file. The PDF previews are in
`/tank/platform/office`. DS keeps its own things in four Docker volumes (see the table above).
Those are not in `/tank` and therefore not in the ZFS snapshot; there is nothing in them that the
platform does not have itself, except work that has not been saved yet (below).

**Unsaved work.** If DS cannot hand a document back to the platform (for example because the
platform was just updated while someone was working), DS keeps it in the volume
`platform_office-lib`. The platform picks up such documents by itself: at its start, when DS is
healthy again, and otherwise every 10 minutes. If the file has not changed meanwhile, the work
simply goes into the file; otherwise as a recovery copy for the owner. If that fails too (quota
full, too large), it is listed on `/beheer` → Office under **Niet opgeslagen**, with
**Terugzetten** and **Verwijderen**.

**Office is starting.** After every DS start (an update, office back on, a reboot of the machine)
it answers after 5 to 15 seconds, but it is still building its fonts. Then it restarts itself, 2 to
3 minutes after the start (up to ±12 minutes on a busy machine), and whatever is open in the
editor at that moment is lost. That is why the platform waits for that restart: meanwhile
`/beheer` says "Start op…", editing is not possible yet ("De editor is nu niet bereikbaar") and no
new PDF previews are made. A PDF preview that already exists and the rest of the platform work
normally. In the first 5 minutes `/beheer` gives no message if DS does not answer yet. If the
platform still has not seen the restart after 15 minutes, editing is allowed again anyway (with a
warning in the app log).

**Office unreachable.** If `/beheer` says office is unreachable (after 2 minutes), check:

```bash
dc ps office
dc logs --tail 100 office
```

- If the container is not running, or keeps restarting: run the install script again. What was
  saved stays. What was typed in an open editor after the last autosave (at most ±5.5 minutes) is
  lost after a crash or out-of-memory of DS; work that DS still had but could not hand over is on
  `/beheer` → Office under "Niet opgeslagen".
- If `/beheer` says office is misconfigured: the secret of DS and that of the platform differ. Both
  come from `OFFICE_JWT_SECRET` in `/opt/platform/.env`; don't change it by hand, and run the
  install script again.
- Too little memory: `docker inspect --format '{{.State.OOMKilled}}' platform-office-1` then gives
  `true`. Give the container more memory in Proxmox.

More, such as rolling back and measuring the load, is in `docs/runbooks/office.md`.

## Media: video and music

With media, folders with films, series, videos or music become a **library**: with posters,
"continue watching", subtitles, a player that works on phone, laptop and TV, and a music bar that
keeps playing while you click on. If a browser cannot play a file itself, the platform converts it
while you watch (with ffmpeg, on the CPU).

**The media worker.** ffmpeg reads untrusted files, and those sometimes contain bugs. That is why
it runs in its own container, `platform-media-1`: without network, without access to your files,
as its own user and with at most 3 GB of memory and 3 cores (if the kernel can set those limits,
as with office). Per job the app gives it only the file it needs. It is the same image as the
platform; nothing extra is fetched.

**On and off.** Media is on after the update, with the worker in its own container
(`MEDIA_SANDBOX=aan` in `/opt/platform/.env`). The script's final text says
`Media: aan (afgeschermd).`, or why not. Switching it off without removing anything: `/beheer` →
**Media** → Instellingen → **Media aan**. If the worker does not start in its container, there is
an emergency exit that runs ffmpeg in the app itself, without isolation:

```bash
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/main/infra/single/install.sh | MEDIA_SANDBOX=uit bash
```

Only temporarily; back with `MEDIA_SANDBOX=aan`. If starting the worker fails, the script does not
stop: the platform keeps working, and videos then only play if the browser can handle the file
itself.

**Uploads up to 50 GB.** A film is large: `MAX_UPLOAD_BYTES` in `.env` is set to 50 GB. You bring
in a whole collection faster with the import (below).

**Importing your collection.** Put the folders on the Proxmox host in `/tank/platform/import` and
give them to the platform there:

```bash
chown -R 110001:110001 <path-on-the-host>/platform/import
```

(the container is unprivileged: uid 10001 in the app is 110001 on the host). Check in the LXC with
`ls -ln /tank/platform/import` that it shows `10001 10001`, then on `/beheer` → Media →
**Importeren** pick the folder, the owner and **Kopiëren** or **Verplaatsen**. How to find the
path on the host, and the rest: `docs/runbooks/media.md`.

**Metadata.** Out of the box the platform takes titles, years and episodes from the names of your
files and from `.nfo` files. With a (free) TMDB key you also get posters and descriptions; you set
it on `/beheer` → Media → Online metadata (stored encrypted, never in `.env`). Use the API Read
Access Token there (the long one starting with `eyJ`). Encrypted means: with a key derived from
the app secret in `/data`. That protects a loose copy of `platform.db`, not a copy of all of
`/data` or a snapshot of `/tank/platform`: those hold the database and the secret together. So
protect those as well as the `.env`.

**Back to 0.6.0.** Preferably not: switch media off on `/beheer` (above), and the rest keeps
working. If the code really has to go back, these are the commands, in this order and with the
full commit of 0.6.0 (`dc` from Handy commands above; the explanation per step is in
`docs/runbooks/media.md`, "Back to 0.6.0"):

```bash
git -C /opt/platform/src fetch -q origin
git -C /opt/platform/src cat-file -e '263abd74d914a9811901e7570ed410866364f4b5^{commit}' && echo "ok: 0.6.0 is there"
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/claude/stappenplan-uitwerken-lu4uv3/infra/single/install.sh -o /root/platform-install.sh && echo "ok: the script is there"
dc stop platform media
dc run --rm --no-deps platform python -m app.cli db-downgrade 0007
PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 PLATFORM_SRC_REF=263abd74d914a9811901e7570ed410866364f4b5 bash < /root/platform-install.sh
```

If the second and third lines don't both say "ok", stop: the rest only once the commit and the
script are there. The script first goes into a file, before anything stops: `curl … | bash` with
an address that does not exist gives one curl line and does nothing else, and then the app would
already be stopped with the schema rolled back. `db-downgrade` asks for "ja". Afterwards the
libraries, the progress and the playlists are gone; your files, including the films and music,
stay. Forward again: the script without `PLATFORM_SRC_REF`. The address is the branch's, as for
updating above; once 0.8.0 is on `main`, `main` may go in the address, without `PLATFORM_BRANCH`.

More, such as reading the status, clearing the cache and the load test on the LXC, is in
`docs/runbooks/media.md`.

## Faces and image search: the analysis container

Since 0.8.1 the platform finds faces in your photos, as suggestions for people, and you can search
photos by what is in them. The install script switches the analysis on by default (see "Updating
to 0.8.1" above). For every user it is still off afterwards, until they switch it on themselves
under Account → Foto's.

**The container.** Face detection runs in its own container, `platform-analyse-1`, from the same
image as the platform: without network, read-only, as its own user (10003), without capabilities,
and with at most 3 GB of memory and 1 core (if the kernel can set those limits, as with office and
media). It cannot open your files: per photo the app gives it only the preview, and gets back only
boxes and numbers. Two small OpenCV models (YuNet, MIT, and SFace, Apache-2.0) live in
`/opt/platform/modellen`; the container may only read them.

**What the script does** (by default; what the switches keep is in `docs/runbooks/gezichten.md`
and `docs/runbooks/analyse.md`): it fetches the models (±39 MB, sha256 verified), puts the
licences next to them, creates `/opt/platform/sleutels/gezichten`, puts its own key
`ANALYSE_WORKER_KEY` in `.env` once, and starts the container. If the analysis was off
(`ANALYSE=uit` in `.env`), this command switches it back on:

```bash
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/claude/stappenplan-uitwerken-lu4uv3/infra/single/install.sh | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 ANALYSE=aan bash
```

If there is less than 105 MB free in `/tank/platform`, the script says
`Let op: weinig ruimte in … voor de gezichten (105 MB aangeraden; ±90 MB per 100.000 gezichten). De analyse gaat door.`
If a download or the start fails, the script says `Let op: …` and the platform keeps working; the
next run tries again. The status: `dc exec -T platform python -m app.cli analyse-status` (the first
line is `Analyse: ok`, or `down` with the reason).

**Image search.** With the analysis on, the script also fetches the image search model (Google's
SigLIP 2, Apache-2.0; ±1.55 GB, sha256 verified), converts it once in a container without network
and then throws the source away; the model itself is ±400 MB, in
`/opt/platform/modellen/siglip2-b32-256`. It needs ±2.5 GB free in `/opt/platform` and 1 GB in
`/tank/platform`; otherwise the script says `Let op: …` and the rest works normally. That fetching
and converting happens once: if the model is there with the right sha256, a later run fetches
nothing. Don't want it: `curl … | BEELD=uit bash` (that stays in `.env`; a model that is already
there stays). More: `docs/runbooks/analyse.md`, "Image search".

Without `ANALYSE=uit` a user sees the switches under Account → Foto's. Every user switches image
search on themselves (off by default). The container then only looks at that user's own photos in
the background, and the user finds them on `/zoeken` in the mode "Wat er op de foto staat" with
words ("dog on the beach"), or from a photo of their own with "Meer zoals deze" in the info panel.
Nothing goes outside. If it is too slow or the container is not running, they get the results of
normal search with a message. `/beheer` → Zoeken en foto's shows the status, with the buttons to
switch it off for everyone and to clear the image index. How fast it is on this CPU is measured by
`dc exec -T platform python -m app.cli beeld-bench`.

**Off:** the same command with `ANALYSE=uit`. That goes into `.env` and stays: a later run without
`ANALYSE` keeps it off too. Then no more download and no container; the models stay in
`/opt/platform/modellen` until you delete that folder yourself. If you switch it off after it was
on, the switches under Account → Foto's disappear, and `/beheer` and `/zoeken` say that it is off
on this server and how to switch it back on. Back to 0.8.0 (above) also works with the analysis
on: the 0.8.0 script removes the container, and the models, the keys and `.env` stay; going
forward again fetches nothing again. More, including what every message means:
`docs/runbooks/analyse.md`.

## Cannot log in (password or 2FA lost)

Whoever lost their password, their phone with the authenticator app or their recovery codes
clicks **Wachtwoord vergeten of kan niet inloggen?** on the login page and fills in their login
(the email address). The server then gives a **code** like `RESET-7KQ2-M9XD-4TNB-H3VA`, valid for
24 hours. That code is random and belongs to an open reset request in the database (only the hash
is stored): nobody can make up a code for a name. The answer is the same for every login, also
without an account; only the admin sees the difference. The user gives the code to the admin, who
pastes it into one command, in the container's console:

```bash
docker exec -it $(docker ps -qf label=com.docker.compose.service=platform) python -m app.cli reset-account RESET-7KQ2-M9XD-4TNB-H3VA
```

The CLI looks up the request, shows which account it is for and right away the temporary
password. An unknown, expired or already used code, or a login without an account, is reported
without changing anything. Instead of the code, an admin can also give the email address.

That switches 2FA off (with the recovery codes and a block after wrong codes), signs the account
out everywhere, removes its passkeys, app passwords and linked devices, and shows a **temporary
password** that works for one hour (`--minuten 30` for shorter, at most 1440). When logging in, the
user first picks their own password and then sets up 2FA again; until then the account can do
nothing else. Files, folders, versions, shares and settings stay as they were. Every reset goes
into the log: `python -m app.cli reset-log` shows the last 50, with when the temporary password was
used and replaced. If it expired, the login page says so, and the user asks for a new code.

If only 2FA is gone and you still know your password, `reset-2fa` also works (without a temporary
password), or another admin on `/beheer`. The same helps if your 2FA is blocked after too many
wrong codes.

In the cluster (ClusterForge) it is the same command, on the node where the platform runs (only
there does `docker ps -qf label=com.docker.compose.service=platform` give an id). Run it in the
Proxmox console of that node, not as a ClusterForge command: otherwise the temporary password ends
up in the ClusterForge log. If the cluster runs a version without `reset-account`, use
`infra/cluster/noodreset.py` (the explanation is at the top of that script).

## Backup

Everything is in `/tank/platform`. A ZFS snapshot of the mount point on the Proxmox host is a valid
backup: the database survives a snapshot like a power failure. The office volumes are not part of
it; whatever is not saved there yet, the platform puts into `/tank/platform` itself within a few
minutes (see "Unsaved work").
From 0.8.0 the install script also makes a copy of the database in `DATA_ROOT/backup` before
every update: `/tank/platform/backup`, without `/tank` `/opt/platform/data/platform/backup` (see
"Updating to 0.8.0 (search and photos)"). That is a safety net for the update, not a backup: it is
on the same disk.
Since 0.8.1 two things are deliberately not in `/tank`, but in `/opt/platform` on the root disk:
the models (`/opt/platform/modellen`; the script fetches them again easily) and the face keys
(`/opt/platform/sleutels/gezichten`). A snapshot of `/tank` therefore does not have the keys: that
way deleted faces cannot be read from that snapshot any more. A backup of the whole container does
have them; how to keep them out of it is in `docs/runbooks/gezichten.md`.
An offsite backup target is still to be chosen.
