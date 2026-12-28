# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/). The release workflow takes the notes of a version
from this file (`tools/release/notes.py`), so every tag `vX.Y.Z` needs a `## [X.Y.Z]` section.
Set the date of a version on the day it is tagged.
Versions before 0.9 are summarised; the full history is in the git log and in `docs/`.

## [Unreleased]

### Added

- **Ten new PDF tools**, so the PDF tools cover what Stirling PDF is used for day to day:
  *Auto-rotate pages* (also scans, through the text recognition), *Deskew a scan* (the content is
  turned back, nothing becomes an image), *Cut pages into parts* (a poster over several sheets, or
  a scan of two pages side by side), *Rename after the title*, *Fill in a form*, *Unlock a form*,
  *Remove signatures*, *Remove attachments*, *Add a QR code* and *Text on a page* (for a form
  without fields).
- **Compare PDFs as an image**: besides the text, two PDFs can be compared as you see them. The
  result is a PDF with what was removed in red and what is new in green.
- **Split a PDF** in a number of equal parts, or at every blank page (a divider sheet between
  documents in one scan).
- **Pick or reorder pages** has ready-made orders (back to front, scanned double-sided, odd and even
  apart, without the first or last page, every page several times), and a range of pages takes
  formulas such as `2n`, `2n-1` and `3n+1`.
- **More formats**: a comic book (CBZ, CBR, CB7, CBT) to PDF and a PDF to a comic book (CBZ); PDF to
  WebP, TIFF (also one file with all pages), GIF and BMP, in color, grayscale or black and white; PDF
  to RTF, OpenDocument (ODT) and EPUB; all A paper sizes and Legal.
- **A saved e-mail (.eml) to PDF** in *E-books and documents*: subject, sender, recipients, date,
  the text and the names of the attachments. It runs in the browser; images on the internet are
  not fetched.
- **Page numbers and watermark**: color, font, bold, a margin, leading zeros, the file name in the
  text, and a watermark at an angle or repeated over the whole page.
- **More options in existing PDF tools**: crop the white edge automatically or by a box you draw; a
  grid of your own and a line around the pages in *Per sheet or booklet*; a size of your own or a
  zoom in *Scale*; redact whole words, regular expressions, whole pages and in a color of choice;
  brightness, contrast, saturation and the color channels in *Adjust colors*; dates and fields of
  your own in *Change metadata*; embedded fonts in *Sanitize*; several layer files in *Overlay*;
  attachments as a portfolio; a bookmark per file and sorting by name or date in *Merge*; a table
  per page in *PDF info*.
- **Sign**: type your name and pick a handwriting, besides drawing.
- **PDF sequences** can be exported to a file and imported again, also on another server.
- **Signing (plugin)**: a timestamp without a signature (proof that the PDF existed like this at
  this moment), a key as PEM text besides `.p12` and `.pfx`, and a report of the signature check to
  print or save as PDF.

### Changed

- **Make a PDF smaller keeps the text.** It now shrinks the images in the PDF and leaves text,
  fonts and a text layer from text recognition as they are, so a scan stays searchable. Turning
  every page into one image is still there as a choice, and a target size makes the file fit.

### Fixed

- **Import from wger 2.6 and later brings everything along (migration 0085).** wger 2.6 replaced the numbers of its sessions, sets, measurements and everything in nutrition by UUIDs. The import skipped rows without a number, so body measurements, nutrition plans, meals and the food diary did not arrive, and no error was shown. Ids of wger are now kept as text. Importing again after the update adds what was missing and duplicates nothing.
- **Workouts, import from wger**: on wger 2.7 and later the body weight is no longer imported a second time as a body measurement, and it still arrives from a wger without the weight endpoint. A set "until failure" keeps its repetitions (with RIR 0), a set in metres is a distance instead of repetitions, and the rest after a set and the routine day of a session come along. Sets logged at the same moment keep the order of wger. An exercise that is only logged in seconds or metres becomes a time or distance exercise, so its sets are no longer shown empty. "Squats" or "Chin-ups" in wger become the default exercise "Squat" or "Chin-up" instead of a second, own exercise. A routine keeps the unit of its repetitions ("60 s", "3 km"). On SQLite the start of an imported session is no longer shifted by the UTC offset; sessions imported earlier keep their time.
- **Nutrition, import from wger**: the meals of a plan are in the order of their time, as in wger.
- **Images to PDF and Merge PDFs accept HEIC photos**, which the file picker already offered.
- **Remove blank pages no longer takes out a page with a short line of text.** A page with text
  always stays, unless you choose otherwise; the removed pages can be saved to check.

## [0.11.2] - 2026-12-25

### Changed

- **New address of the project**: the source is now at `github.com/jbogaert-labs/homecloud-x` and the documentation at `docs.jbogaert.be/homecloud-x/`, including the one-line installers. The image stays `ghcr.io/jbogaert-labs/media` and the install folder stays `/opt/media`, so existing installs keep their data and nothing has to be moved. Use the install and update commands from the new address from now on.
- **About & updates** treats the earlier repository name as the same source, so an existing install does not report a different source.

## [0.11.1] - 2026-12-24

### Changed

- **Fixed image name and install folder.** Release images are always published as `ghcr.io/jbogaert-labs/media`, and the one-line installers always use `/opt/media` (Windows: `%USERPROFILE%\media`), even if the repository is renamed. Existing installs and their data volumes stay where they are.
- **Long texts are read faster**: playlists, podcast feeds, recipe pages, documents and task imports with very long texts.

### Security

- Small security improvements. Updating is recommended.

### Fixed

- **About & updates keeps finding new releases if the repository is renamed on GitHub.** The release check now follows GitHub's redirect to the new address.
- **Recurring budget transactions keep their day (migration 0084).** A monthly transaction on the 29th, 30th or 31st moved to the 28th after February and stayed there. The series now remembers its day and falls on the last day of shorter months.
- **A deleted user leaves no settings behind.** Per-user settings, the user's website keys and NAS share accounts are removed, and notifications and weather alerts are no longer sent to users that no longer exist or are disabled.
- **Self-update never stays "running" forever.** An update that is stopped or fails at any step now records which step failed, and a request or status older than 4 hours no longer blocks the next update.
- **The cluster live bridge keeps running after a dropped connection.** A lost batch makes open apps reload their state, and a stopped sender or listener restarts.
- **Jobs of another live process are not taken over (migration 0084).** Each job records the process that runs it and a heartbeat; a starting process only puts back its own jobs, jobs from before this change, or jobs without a recent heartbeat. On PostgreSQL, two processes that start at once take turns on the database upgrade.
- **NAS sync skips names that differ only in case**, and reports them, instead of overwriting one with the other. A file that changed on the NAS during a round is no longer overwritten.
- **Time zone and cluster settings are checked at start.** An invalid time zone, a cluster node without `name=ip` or an access token shorter than 2 minutes stops the start with a clear message. The web app refreshes its token in time for short token lifetimes too.
- **Copying a SQLite database to PostgreSQL** stores times without a zone as UTC and drops NUL characters instead of failing.
- **Bank file import**: ING dates (YYYYMMDD) and amounts like "1.500" are read correctly, lines that cannot be read are counted and shown instead of skipped silently, and a column set to "none" stays unused.
- **Calendar**: yearly events with months in any order (`BYMONTH=8,4,1`) show every month, and reminders for all-day events use local midnight.
- **Workouts**: weight files with mixed delimiters are read line by line, and weights under 20 kg are skipped as invalid.
- **Out-of-range input gives 422 instead of 500**: dates outside 1900-2200, amounts over 10^15 cents, place ids over 64 bits, transfer sizes, wger keys with spaces and scraper columns without a name.
- **Virus scan: failed scans are retried (migration 0084).** A file that could not be scanned while the scanner was running (for example during a restart) was never tried again. Failed scans are now retried after 5 minutes, then twice as long each time (at most a day apart), and given up after 8 attempts. A file over the scanner's own size limit is marked too large and not retried. *Files* shows the reason and the time of the next attempt. Files that failed before the update are retried right away.
- **Photo timeline**: archived photos are checked with one lookup instead of one per photo; the month list over 50,000 photos is about a third faster on PostgreSQL.

## [0.11.0] - 2026-12-24

### Added

- **`python -m app.cli blobs-check`** compares the database with the files on disk, for example after a restore. `--opzij` moves files without a reference aside; it deletes nothing.
- **Alerts on server problems (standalone, off by default)** (`api/app/systeemwacht.py`): with
  `PLATFORM_ALERT_WATCH=true` the app checks the status of `/beheer` every minute (database,
  storage folder, background jobs, HTTPS). A problem that stays for 3 minutes notifies the admins
  once (bell, push via ntfy, mail) and again when it is resolved; with the database down it goes
  straight to the central ntfy and `PLATFORM_ALERT_MAIL`. `PLATFORM_ALERT_HEARTBEAT_URL` pings
  healthchecks.io or Uptime Kuma, for when the whole server is down. In a cluster ClusterForge
  does this; the watch does nothing there. See *Configuration*.
- **Turn the background off without losing the photo.** *Admin → Branding* has a *Show background*
  switch next to the background photo. Off looks exactly like an installation without a
  background; the photo stays stored and comes back when the switch is turned on again. Choosing
  a new photo turns it on.
- **The accent color stays readable in light and dark mode.** A custom accent color is now
  adjusted per theme: where needed it is made slightly darker (light) or lighter (dark) until
  links and borders reach a contrast of at least 4.5:1 against the page and panels. A color that
  is already readable is used as chosen, and without a custom color nothing changes.
- **Disk usage** (plugin `schijfgebruik`): see what takes up the space, like QDirStat. A map in which every block is as large as the folder or file, the largest files and folders, usage per type, format and age, and cleaning up: move to the trash or remove older versions. Administrators can also look at the disk of the server (read only). See `docs/schijfgebruik.md`.
- **Watch statistics** (plugin `kijkstatistieken`, migration 0082): who watched what, when and on which device, like Tautulli. Charts per day and hour, the most watched films and shows, direct or transcoded and why, and the full history with search and export. Administrators see everyone and can get a notification when someone starts or stops; others only see themselves. See `docs/kijkstatistieken.md`.
- **Website changes: more of changedetection.io.** Follow the price and stock of a product; only get a notification when words appear or disappear, an amount passes a value or a product is back in stock; send your own headers; and import a backup of changedetection.io or a list of addresses. Pages that need JavaScript open in the optional page browser (`infra/page-browser`), with steps and a picture. Migration 0076. See `docs/websites.md`.
- **Vehicles: more of LubeLogger.** A reminder for service by odometer, a planning board, parts in stock, attachments per entry, charging of electric vehicles in kWh/100 km, editing of log entries, and a maintenance report to print or save as PDF. The import from LubeLogger now also brings attachments, the planner and supplies. See `docs/thuis.md`.
- **Share a vehicle or plant** with a person or a group, to look at or to keep up together, with its folder and reminders. Migration 0077.
- **External storage: more of FileZilla.** A transfer queue that continues after an interruption or a restart, with pause, retry and a choice for files that already exist; uploading whole folders; comparing a folder on the server with one in Files; changing permissions; importing the sites of FileZilla; and WebDAV (Nextcloud, ownCloud, a NAS). Migration 0078. See `docs/externe-opslag.md`.
- **Cameras: more of motionEye.** Smooth live video instead of one picture per second, masks for parts of the picture that should not count as motion, a weekly schedule for recording or only for notifications, a timelapse video per day, and a webhook on motion (for example for Home Assistant). Needs camera recorder 1.3.0; rebuild it from `infra/camera`. An older recorder keeps working without these. See `docs/camera.md`.
- **Downloader: more of pyLoad.** Archives with a password are extracted with the passwords you give, downloads can wait for set hours (with *Start now* for one package), and a user script brings the Click'n'Load button of websites to the downloader. *Extract* in Files now asks for the password of a zip, 7z or rar. Migration 0079.
- **Translate for other apps** (plugin `vertaal-api`, off by default): programs that can use a LibreTranslate server translate through the platform, with an app password as the key.
- **Translate (own engine) on arm64**, such as a Raspberry Pi 4 or 5 with a 64-bit system. amd64 servers fetch nothing again.
- **PDF sequences.** Save several PDF operations with their settings under a name, and run them after each other on one PDF, a selection or a whole folder.
- **Sync: encrypted sharing and speed limits** (plugin `sync`): share a folder with a device you do not trust, compatible with the untrusted devices of Syncthing, and limit the speed for everything together or per device. Migration 0080.
- **Convert Kindle books**: the e-book tool reads MOBI and AZW3 (without copy protection) and writes MOBI. Images and the cover now come along in every format that can hold them.
- **Sign with your own certificate** (plugin `ondertekenen`): a digital signature with a `.p12` or `.pfx` file, next to signing with the eID. The file and its password are not stored.
- **Notification centre: silence threshold per channel.** Each channel can have its own number of hours before it is reported as quiet.
- **New password, apps disconnected.** Changing your password also disconnects apps and devices: app passwords, paired phones, secret calendar and feed addresses, and phone notifications. On by default, with a checkbox to keep them.
- **Reverse proxy check.** Admin → Status says so when requests arrive through an https proxy that is not in `TRUSTED_PROXIES`.
- **Self-update: signed versions (optional).** With a file `update-signers` next to the installation, the update only accepts a tag signed by one of those keys.
- **Ansible roles: sign-in for the data layer.** etcd, Patroni and SeaweedFS ask for credentials and listen on the private interface only. The playbooks need a few new secrets, see `infra/README.md`.
- **Two-factor setup on a phone**: a link next to the QR code opens the authenticator app with
  the key filled in.
- **Installer**: a failed image download now says to check the connection and run the same
  command again, instead of only the raw Docker error.
- **Install docs**: how to uninstall the one-line install (`docker compose down -v --rmi all`
  before the folder is deleted, with a warning that all data is gone), and a note for a minimal
  Debian (`apt install curl` first; as root, leave out sudo).
- **Image tags with a `v`**: a release now also tags the image `vX.Y.Z` and `vX.Y`, next to
  `X.Y.Z`, `X.Y` and `latest`.
- **Repository checks**: the organisation's shared workflow checks for Dutch text in the English
  version and for dead links on every pull request.

### Changed

- **The app is called HomeCloud-X everywhere**: the web app, notifications and mail, passkeys and
  the authenticator app, DLNA on the TV, and the Android, Windows, Linux, macOS, LG and Samsung
  apps. App ids, folders, image and service names stay the same, so updates and saved passkeys keep
  working. An authenticator entry that already exists keeps its old label.
- **A plugin that is new in an update starts off.** *Watch statistics* and *Disk usage* no longer
  turn themselves on when an existing installation updates.
- **The status address on the LAN** (plugin `statusadres`, an address without a login) is off on a
  new installation.
- **About & updates** shows the commit a build was made from, instead of only the tag.
- **Live TV channels on your own network** need a playlist that is a file or comes from your own network.
- **Changing a server address asks for the password again** (plugins, remote storage, mail). Clearing the address also removes the stored password.
- **Account reset by an admin.** A new password set by an admin and the command `reset-account` now
  also remove the passkeys, app passwords and linked devices of the account. The user adds them
  again afterwards.
- **Client apps** are fetched from the releases of this repository.
- **One English vocabulary.** The English texts of the web app and the Android app use American
  spelling (color, favorite, recognize, center, license), "sign in" instead of a mix of "log in",
  "login" and "sign in", "movies and shows" as in the menu, "two-factor" and "manually". Option
  values in English texts read `on`/`off` (the installer accepts both, `PRINTSERVER=on` too).
  Counts such as "1 users" are singular where they should be.
- **API errors in the installation's language.** A client without `Accept-Language` (a script,
  curl, an app) gets errors in the language chosen in Admin → Branding, then
  `PLATFORM_DEFAULT_LOCALE`, and English when neither is set. Before, it always got Dutch.
- **Tools can be found by English synonyms** ("resize", "merge", "redact"), not only by Dutch ones.
- **The server log is in English.** Log messages of the API and its background jobs were Dutch;
  they are now English, so logs can be read and shared in issue reports. Texts shown to users are
  unchanged.
- **Files on a phone: one plus button.** Upload, Upload folder and the New items (folder, text
  file, note) sit behind one *Add* button instead of five buttons in the header.
- **A new installation starts with fewer plugins on.** The download and IPTV plugins (The Pirate
  Bay, Movie and series downloads, Lidarr, Downloader, YouTube, Live TV) and every experimental
  plugin except About & updates are now off by default; an admin turns them on in *Admin →
  Plugins*. Existing installations are not affected: on the first start after the update, every
  plugin that was on by default stays on (`plugins.keep_old_defaults`).
  `PLATFORM_PLUGIN_DEFAULTS=aan` keeps the old defaults (the test suites use it).
- **Media is on in the one-line install.** `deploy/compose.yaml` now sets
  `PLATFORM_MEDIA_ENABLED=true` (`MEDIA_ENABLED=false` in `.env` turns it off), as the README
  promised. Before, Movies, Series, Music and Live TV showed "Page not found" and text
  recognition of scanned PDFs waited forever.
- **Docs for the one-line install**: what is on after a new install, a backup and restore of the
  Docker volume, how to update and how to pin a version. The privacy
  page now lists the GitHub connection of the plugin Client apps.
- **Admin → About & updates** tells a one-line install how to update, instead of pointing at
  `install.sh`.
- **Installers**: "Install Docker now?" defaults to yes (`[Y/n]`); before, pressing Enter stopped
  the installation.
- **SECURITY.md** states that no human third party has audited the project yet.
- Internal notes left the repository root, and the docs no longer
  name the maintainer.
- **English loads as fast as Dutch.** The English error texts (56 small catalogs) are now one chunk that loads in the background instead of 56 requests the first screen waited for. Until it is there, errors show the server's text, which is already English. Before, the English first screen took about twice as long as the Dutch one.
- **Indexes on every foreign key (migration 0073).** 65 foreign-key columns had no index, so deleting a file, a user or a blob made the database scan whole tables per row. Emptying the trash with 200 files went from 10.2 s to 38 ms on a database with 600,000 plays; collecting unused content no longer scans `version` per blob. A test keeps new foreign keys from coming in without an index.
- **A quieter idle server.** Background rounds that end the same way as last time are recorded at most every 10 minutes instead of after every round, and the downloader queue waits for a change instead of asking the database every second while nothing is queued. Admin → Background still shows the latest round right away.
- **Storage used is a counter, not a sum (migration 0075).** What a user stores (files, the trash and earlier versions, plus the file count) was summed over all their files on every app start, token refresh, upload and bell: 100 ms (plain sum) to 600 ms (split with the trash) at 300,000 files on PostgreSQL. Database triggers on files, versions and users now keep that split per user exact in the same transaction, so `/auth/me`, the quota check of each upload, the bell and Admin → Users read one row instead.
- **Admin → Plugins is sent gzip-compressed** (142 kB → 36 kB); it holds no secrets.
- **No preview job for files that cannot have a preview.** Every upload queued a preview job, also for archives, binaries and other content without a thumbnail, media data or conversion; the worker then woke up only to record "no preview". Such files now get that result at upload, so a folder of 1,000 of them adds no work to the queue.
- **The photo settings are fetched once per page.** The three photo blocks on the Account page each asked for the same settings at the same time; they now share one request.
- **The database under load.** The photo timeline and the storage usage per user no longer build a list of all trashed folders for every request. On PostgreSQL a statement stops after 120 seconds and a wait for a lock after 30, a busy database gives a "try again" (503) instead of an error, and the pool is configurable: `PLATFORM_DB_POOL_SIZE` (5), `PLATFORM_DB_POOL_OVERFLOW` (10) and `PLATFORM_DB_COMMAND_TIMEOUT` (120, `0` for no limits). On SQLite a request waits up to 30 seconds for another write, so copying a large folder no longer makes other changes fail.
- **Old rows are cleaned up.** An hourly job removes expired sessions (after 7 days), failed jobs and find-my-device commands (90 days), and closed problem reports, the transfer log and the markers of deleted calendar items (180 days). A calendar app that has been away longer than that syncs everything again.
- **Migration 0081**: one queued job per key, indexes for the clean-up and for the notification overview, and eleven indexes removed that another index already covered.
- **Backup docs**: how to copy a running platform safely, what a database copy leaves out, how to check a restore, and what to copy in a cluster.

### Security

- Several security improvements across the platform. Updating is recommended.

### Fixed

- **About & updates in English:** the ClusterForge update steps named the buttons in Dutch.
- **Folder picker:** on pages outside Files (Downloader, Signing, Home, OPNsense and others) it
  showed keys such as `browser.picker.mine` after a reload; it now loads its own texts. While a
  folder is loading, its confirm button waits, so a quick click no longer copies, moves or
  extracts into the previous folder.
- **Printers:** the paper sizes Letter and Legal show their names instead of a key.
- **Navigation in English:** route instructions, place names and the spoken voice follow the app's
  language instead of always Dutch.
- **Server texts in English:** Jarvis, the FitTrackee import, sync folders and default names
  (Personal calendar, Tasks list, "Morning run") follow the interface language.
- **Several active nodes: cleaning up no longer races with an upload.** On PostgreSQL, a node that
  removed content nobody used any more could also remove the copy another node had just received.
  Cleaning up and uploading now take a lock on that content in the database
  (`app/bloblock.py`). Nothing changes on a single server with SQLite.
- **Several active nodes: an upload can continue on another node.** The lock on a running upload
  lived in the memory of one process, so two nodes could write or finish the same upload at once.
  On PostgreSQL the node that is busy with it now holds a lease in the database
  (`app/uploadlease.py`, migration 0083), and reserving room in a quota is done by one node at a
  time.
- **No more endless waiting on a silent connection.** An upload resumes by itself, open tabs no longer wait for each other, and the app opens from its kept copy when the server does not answer.
- **Printing from the Markdown and e-book tools** keeps its layout, and too many requests no longer lead to the login screen.
- **Steadier server**: bounded request sizes, and an unexpected error is a readable message in your language.
- **Small things**: better contrast in the light theme, fewer requests from pages in the background, and three texts that stayed Dutch in the English app.
- **"Degraded" on every one-line install.** The note that the media worker runs inside the app is
  still shown under Admin, but no longer counts as a problem. The dashboard shows such notes in your
  own language instead of always in Dutch.
- **Settings in `.env` of the one-line install** that had no effect: `ALERT_WATCH` and the other
  `ALERT_` keys, `HEALTH_TOKEN`, `PASSKEY_RP_ID` and `MAX_UPLOAD_BYTES`. New: `TIMEZONE`; a new
  installation takes the time zone of the machine.
- **The installer after an update** no longer asks to create the admin account.
- **`deploy/quickstart.sh`** stopped on a file that does not exist.
- **The first calendar, address book and task list** of a user who uses English are called *Personal*,
  *Contacts* and *Tasks*. Existing ones keep their name.
- **Texts about one particular graphics card and server** in AI upscaling and Whisper are gone, and
  *Search by image* under Account says so when the server does not have it.
- **Docs**: HTTPS is under *Admin → Security*, where the logs of a one-line install are, which
  subtitle sites are asked by default, and which plugins start on.
- Sync: the port in the address for your devices no longer has a thousands separator.
- **Text fields** no longer stick out of the page on a phone.
- **Home:** fixed reminders are shown in the language of the app, and pages with a wide log no longer run off the screen on a phone.
- **Phone layout.** The notification panel stays on screen instead of running off the left edge.
  Account, Admin → Users and Admin → Security are no longer wider than the screen. Photos folds
  its ten filters behind one button and keeps the year scrubber between the header and the bottom
  bar. Files, Photos and Admin keep their buttons and tabs in one row that scrolls sideways. The
  viewer gives the file name its own row. Touch screens get larger checkboxes and no keyboard
  shortcuts in menus or the search field.
- **A page of a plugin that is off** says so, with a link to Admin → Plugins, instead of
  "Not found".
- **Sign-in page:** "Show password" sits next to its checkbox, and the product name is shown.
- **No raw error text on screen:** a failed release check and the client-app round on `/apps`
  explain what went wrong; the technical cause goes to the log or under "Technical details".
- **Interrupted upgrades on SQLite.** A failed or interrupted upgrade no longer leaves the
  database half migrated: the schema changes and the recorded revision now commit or roll back
  together, so the next start continues instead of stopping with "table ... already exists".
- **Monthly events that started years ago** no longer disappear from the calendar and their
  reminders (after about three years for monthly, longer with an interval).
- **Photo timeline on PostgreSQL.** The app's connections now turn PostgreSQL's JIT
  compiler off. The month list of a large photo library had a high estimated cost, so
  PostgreSQL first spent about 0.75 s compiling the query, which itself takes about 0.1 s.
- **Long tracks keep playing after a short network interruption.** When the connection of a track
  that is still loading drops, the music player now continues with a Range request from the first
  missing byte, instead of starting the download over and stopping with "network error". What is
  already buffered keeps playing. While the server is unreachable it tries again for about a
  minute, and an expired session is renewed on the way.
- **Seeking and a lost connection no longer get in each other's way in the music player.** For
  tracks the browser plays directly (such as FLAC without gapless data), a connection lost right
  after a seek sent the player back to the old position, and one lost after rewinding could stop
  it with an error. It now continues from the place that was chosen, also when that happened
  while it was reconnecting.
- **Moving imports on SeaweedFS keep the source until the copy is proven.** Files moved in from a
  folder on a SeaweedFS mount got a hard link in the store before the source was removed, and
  some of them later turned out to have lost their content. The exact cause is not established, so
  the app no longer relies on hard links there. It copies the file, reads the copy back,
  compares the SHA-256 and only then removes the source. If the copy cannot be proven identical,
  the source stays and the file is listed as skipped. The same applies to staging downloads for
  films, series, music, books and torrents, and to folder sync. Moving on SeaweedFS therefore
  takes longer and temporarily needs room for a second copy. Other file systems still use links.
- **One name per folder, also when requests arrive together (migration 0074).** Ten "new folder" requests with the same name at the same moment made ten folders; a unique index now lets one through and gives the others 409 `name_taken`. Folders that already hold such twins keep all of them: the oldest keeps its name, the others get a numbered name such as "Photos (1)". Nothing is deleted.
- **Weather and the notification board no longer log errors when two rounds meet.** The background round and a page request that wrote the same new setting at once failed on its unique key (a 500 or "weather: round failed" in the crash reporter). Settings are now written with an upsert and the weather fetch takes one lock. The Refresh button and the background round of the notification board now take turns, and a problem that another round stored first is skipped quietly.
- **The downloader queue works after the server restarts its event loop.** Its wake-up event was created once per process and bound to the first loop, so a later loop stopped the queue with "bound to a different event loop".
- **Odd input gives an error message instead of a server error.** A login with a NUL character, a lone surrogate or a 20,000-character address, and a path with `%00`, ended in a 500. They now get 4xx, and the login request has an 8 kB limit.
- **Self-update: a tag moved upstream no longer blocks the update.** `zelfupdate.sh` now fetches with `git fetch --force --tags`. Before, Git refused to overwrite a local tag that had moved upstream ("would clobber existing tag"), so the update stopped with "tag not found" and nothing changed.
- **Sessions**: the web app renews the access token before it expires, so requests no longer fail first and retry.
- **Background tasks**: a cancelled round is shown as stopped instead of failed.
- **Disk management**: *Import pool* and *Mount a dataset in a container* work again.
- **Uploads and the NAS** check the free space while writing, also without a quota, and always leave some space free on the disk.
- **Self-update** only goes to a version that builds on the installed one.
- **Markdown** inside links and image descriptions stays as written.
- **Weather**: two requests that store the same place at the same time no longer cause an error.
- **Downloads and streams no longer keep a database connection.** A few slow downloads could use up all connections, after which every request failed.
- **A database failover in a cluster**: the app only connects to the primary, drops dead connections right away and reports in `/health/ready` when the database is read-only. A background job that lost its lock stops instead of running on two nodes.
- **The same job could be queued twice** when two requests came in at the same moment.
- **YouTube subscriptions** changed while the hourly round was running were overwritten by it.
- **An update with a long migration** is no longer treated as failed after a minute: the install script waits up to 15 minutes while the database is being updated.
- **Self-update rollback** also restores `platform.db-wal`, so the latest changes are not lost.

## [0.10.1] - 2026-12-21

### Added
- **Live updates across cluster nodes**: on PostgreSQL every live event (SSE) also goes to the
  other nodes and processes through `LISTEN/NOTIFY` (`app/livebridge.py`), so an upload on one
  node shows up live for someone connected through another, and WebDAV folder ETags stay right
  on every node. No Redis needed. Events too large for `NOTIFY` (over ~8 KB, e.g. big bulk
  actions) make those users' connections on the other nodes reconnect and reload; after a lost
  database connection every connection reloads once. On by default with PostgreSQL;
  `PLATFORM_LIVE_CLUSTER=false` turns it off. SQLite is unchanged.
- **Disk management** (plugin `schijfbeheer`, off by default): a new page Admin → Disk
  management, the first step towards replacing a separate NAS such as TrueNAS. It reads the
  Proxmox VE API with an audit-only API token and shows, per node, the disks with SMART health and
  SSD life left, the ZFS pools, the Proxmox storages and the root disk and mount points of every
  container. Read only: nothing changes on the host. The token is only ever sent to a server whose
  certificate matches the configured SHA-256 fingerprint. See `docs/disk-management.md`.
- **Disk management: health check and details.** SMART attributes per disk and, per ZFS pool,
  the vdev tree with read/write/checksum errors, the scan line and the last scrub. An hourly
  check notifies the admins (bell, ntfy, mail) of a failing or worn disk, a degraded or 80 % full
  pool, a scrub older than 35 days or an offline node, and again when it is solved.
- **Disk management: changes through the Proxmox API.** With the new plugin option *Allow
  changes* (off by default) an admin can add a disk (mount point) to a container, grow a mount
  point, and create a ZFS pool from empty disks. Every change shows a dry run with the exact
  command and its warnings first, is checked again against the host right before it runs, and
  needs a typed confirmation (the CT number, or the serial number of every disk for a new pool)
  and the admin's password. Every change is written to the security log.
- **Disk management: ZFS through ClusterForge.** With a ClusterForge address and an API token
  that has the scope `zfs`, every node gets *Show ZFS*. From there you can:
  - start or stop a scrub;
  - expand a pool with a new vdev;
  - attach, replace or expand a disk;
  - add a log, cache or special device, or remove a log or cache device;
  - turn autoexpand and autotrim on or off;
  - create datasets and set their properties;
  - make and remove snapshots, and set the ARC limit.

  Every change has the same dry run, typed confirmation and password as the Proxmox changes.
  New **automatic snapshots** per dataset (every hour, day or week, keep N) only ever remove
  their own snapshots.
- **Disk management: moving off TrueNAS.** *Show ZFS* lists pools that can be imported, such as
  a TrueNAS pool after Export/Disconnect, and imports them without force or upgrade. A ZFS file
  system can be bound into a container, read-only by default, to bring its files in with the
  normal import. Needs ClusterForge with the actions `pool_import` and `ct_bind_mount`.
- **Read a folder in place** (disk management, migration 0072). A NAS map of a library can now
  be read-only: the library reads its files in place from a folder (for example a ZFS dataset
  bound read-only into the container) and never writes, renames or removes anything there. What
  you add or remove in the platform stays in the platform.

### Security
- *SSO for the client apps*: after signing in at the provider, the browser now asks "Sign in to
  the app as …?" before a one-time code goes to the Android or desktop app. A link crafted by
  someone else could otherwise hand a code for your account to their app without a click when
  you were still signed in at the provider. Cancel sends `sso_cancelled` to the app.
- *Passkeys*: new setting `PASSKEY_RP_ID` (`PLATFORM_PASSKEY_RP_ID`). Set to the public domain,
  passkeys are only created and accepted for that host name, whatever Host header a request
  carries. Empty keeps the old behaviour (the host name of the request).
- *Site check* (Network testing): for users who are not an admin, every connection now goes
  through the same address guard as the other fetchers. A redirect (of the page or of
  `robots.txt`/`sitemap.xml`) or a DNS answer that changes between check and connect could
  still reach an address in the own network. The TLS check connects to the address that was
  checked.
- Secrets at rest: the 2FA secret of every account and the secret plugin settings (tokens,
  passwords, API keys) are now stored encrypted in the database (AES-GCM with a key derived
  from the app secret). Existing values are encrypted at the first start of this version. A
  copy of the database alone (a backup, a dump) no longer reveals them. Restoring the database
  on an installation with a different app secret means 2FA must be reset
  (`python -m app.cli reset-account`) and plugin secrets entered again.
  `python -m app.cli db-downgrade` first decrypts these secrets and the SMB hashes again, so
  a rollback to an older version keeps 2FA login, plugin settings and SMB sign-in working.
- *Account*: creating an app password or adding a passkey now asks for your password (and the
  2FA code when 2FA is on). A stolen session can no longer add a lasting way to sign in.
- *Nextcloud login flow* and *printing* (IPP): a wrong password now counts towards the
  per-account lock, like signing in on the website. Printing with the normal password is refused
  for accounts with 2FA (use an app password); before, it bypassed the second factor.
- *SMB*: the NT hashes (password equivalents for SMB) are now stored encrypted, and the hash of the
  normal password is only kept for users with SMB access and without 2FA. Hashes stored before
  this version no longer work: sign in on the website once, or create a new app password.
- *Tasks*: a task attachment could be any file whose id the user knew. A CalDAV client could
  write a reference to another user's file into its own task, and the attachment download
  served it without an access check. The download now requires read access in Files (or that
  the file is an attachment of the shared list), and references to files are kept only when
  Tasks itself added them.
- Uploads in chunks (Nextcloud clients, WebDAV) and `curl` uploads to *Transfer* could fill the
  disk: chunked uploads were checked against the quota one upload at a time, `curl` uploads not
  at all, and users without a quota had no limit. All running chunked uploads of a user now count
  together, `curl` uploads respect the quota, and no upload may leave less than 1 GiB free on the
  disk.
- Build tooling: Vite 8.4.4 (GHSA-p4f5-76q4-ffq7, a network-exposed development server could run
  code). Only the development server was affected; the built app is unchanged.
- *Self-update* (installations without ClusterForge): the update script runs as root but worked
  in folders the app can write (`<data>/updates`, `<data>/backup`). A compromised app could
  have used a symlink there to make root overwrite or take over any file, or have put its own
  `.env` into the backup used for a rollback. The script now touches those folders only as the
  app user, and keeps `.env` and the commit in a backup folder owned by root.
- *VaultX snapshots*: the page and its signed download link are now for admins only. Before,
  every signed-in user could download the encrypted vault snapshot.
- *NFS shares*: `..` at the top of a mounted share no longer leads into the owner's whole file
  tree. The file handle now carries the share, and its rules (allowed addresses, read-only) are
  checked on every request; with *Shares only* on, handles outside a share are refused.
- *Single sign-on → link account*: the link ticket only works in the browser that confirmed the
  link. A ticket sent to someone else as a link can no longer tie their provider login to your
  account.
- *Transfer*: the download limit could be bypassed with a Range request (`bytes=1-` returned
  almost the whole file without counting). A Range request now only resumes for free when the
  same client downloaded that file (counted) in the last 24 hours; otherwise it counts.
- *Diagrams*: a shared `.diagram` file could run script in the browser of whoever opened it.
  The editor checked only the id and type of a shape; a number field such as the line width
  could hold text that ended the SVG attribute and added markup. Every field of a shape and a
  connection is now checked for its type and range when a file or draft is loaded, and the
  SVG builders only ever write numbers into number attributes.
- Uploaded `.js`, `.mjs`, `.css` and `.wasm` files are served as plain text. They were served
  with their real type on the app's own address, so an injected `<script src>` or stylesheet
  link to a download URL would have loaded them under the app's content security policy.
- *Websites*: a CSS filter with a long run of `[-=` could still make each match attempt scan to
  the end (polynomial regex, found by CodeQL); an unquoted attribute value no longer holds `[`.
- *Websites*: a long CSS filter could keep the server busy for minutes (exponential regex
  backtracking, found by CodeQL). Attribute values in a filter are now matched without
  ambiguity, so any filter is checked at once.
- *Sync*: the private key of the sync identity was briefly readable for other users of the
  host while it was written (created with the default umask, then restricted). It is now
  created with mode 600.
- *Crash reporter → Report on GitHub*: the prefilled public bug report no longer contains the
  address of your server, private IP addresses or the node name (they become
  `media.example.com`, `192.168.0.x` and `node`).
- Dependency updates for known vulnerabilities: dnspython 2.9.2 (CVE-2026-128089) and
  opentelemetry-api 1.46.2 (CVE-2026-126360).
- *Push notifications* (ntfy client) and *import from wger* (Workouts, Nutrition): a user who
  is not an admin can no longer point the server at an address in the own network (router,
  hypervisor, another container, cloud metadata). Every request, also each redirect, is
  checked; an admin can still use a server on the LAN, as for podcasts and calendar
  subscriptions.
- *Websites* and *Web scraper*: watching or scraping a page in the own network is now off by
  default. With the option *Internet only* switched off, only an admin may reach the LAN;
  other users never can.
- Server-side fetches (websites, web scraper and its webhook, podcasts, calendar
  subscriptions, *Home* web pages, the downloader) now connect to the exact address that was
  checked. A host name that resolves to a public address at check time and to a private one a
  moment later (DNS rebinding) can no longer reach the own network. Shared address space
  (100.64.0.0/10), NAT64 and IPv4 addresses wrapped in IPv6 count as private too.
- *External storage* and *Mail*: a user who is not an admin can no longer connect to a server in
  the own network; NFS shares are admin-only. Mail sent through the server's own relay must use
  the user's own address as sender.
- *Office*: after signing out on another device, an open document editor of that login could
  reconnect for up to 15 more seconds. A permission check that was still running while the
  sign-out happened stored its stale "allowed" answer in the cache that the sign-out had just
  cleared.

### Fixed
- *Webscraper*: *Save and fetch* on a new job could stop with "This job is already running",
  because the scheduler had already started the first fetch of the new job. That now counts as
  started, and the page opens the job.
- *Search*: the time budget of a search (180 ms) now counts from the start of the request, and
  the last round (names only) gets only what is left of it. Before, the permission checks and an
  overrun of the first round came on top, which pushed slow searches just past 200 ms on
  PostgreSQL.
- Error messages of the in-browser emulator and of ListenBrainz showed in Dutch in the English
  app: they had no English text yet.
- *Photos*: the timeline month list (`GET /photos/months`) got slower in 0.10.0 on large
  libraries (about 110 ms instead of under 100 ms on 50,000 photos): the check that hides a RAW
  file next to its JPEG now compares the extension once and finds the JPEG through the index.
- The rollback steps in the install README and the search runbook named the backup copy
  after an old migration (`platform-0066-<tijd>.db`); it is named after the current one.
- The container log of the app showed no warnings or errors of the app itself since 0.10.0
  (such as "mediaworker niet bereikbaar"): the crash reporter's log handler switched off
  Python's default output.
- *Photos → Memories* got slower in 0.10.0 (p95 60 ms instead of under 50 ms on 100,000 files):
  finding the RAW file next to each photo read every file of its folder; it now looks up only
  the possible RAW names through the index.
- A plugin setting changed under *Admin → Plugins* could briefly fall back to the old value
  (up to 5 seconds) when a background task read the settings at the same moment.
  in: the page it opens now goes without `Cross-Origin-Opener-Policy`, so the page you scrape can
  hand it over.
- A new version that came out right after the first visit was taken without the *New version
  available* notice.
- The first load of the web app was over its budget (118.4 KB): the TV remote-control keys now
  load only on a TV.
- The cluster update script now creates the data folders of the *Podcasts* and *Music
  recognition* plugins (Permission denied on the first update).
- `install.sh`: checks with `grep -q` at the end of a pipe could fail at random under
  `pipefail`; they now read from a here-string or process substitution.

## [0.10.0] - 2026-12-19

### Added
- **Media like Plex**: what Plex has for movies and series and Media still lacked.
  - **Filters** in a movie or series library: genre, person (director, creator or actor),
    watched / in progress / unwatched and decade, plus sorting by **rating** and **random**.
    Genres and names on a movie or series page are links to the filtered library.
  - **Score, genres, director/creators and cast** on the movie, episode and series page, and a
    **More like this** row (same genres, director or actors, in your own libraries). Stored per
    TMDB title in `media_facts` (migration 0070) by the existing TMDB round; titles fetched
    before this get the new fields in the next rounds.
  - **Watchlist** (*On my list*) for movies, videos and series, per profile, with a row on the
    media start page. A movie drops off once you watched it, a series once you watched every
    episode.
  - **Mark watched / unwatched** on the movie page, per episode, per season and for a whole
    series, and **Random episode** on the series page.
  - Start page rows **Top rated** (what you have not seen yet) and **Because you watched …**.
  - **History** (`/media/geschiedenis`): everything you finished, newest first, with a **year in
    review** (movies, episodes, hours, your genres and series, busiest month).
  - **Surprise me** (own idea): a random unwatched movie, optionally of one genre and short
    enough to be over by a time you pick (bedtime).
  - New endpoints under `/api/v1/media`: `home/more`, `items/{id}/about`, `shows/{id}/about`,
    `libraries/{id}/genres`, `watchlist`, `surprise`, `history`, `history/stats`; the items list
    takes `genre`, `person`, `watched`, `decade` and `sort=rating|random`.
- **Music like Plexamp**:
  - **Star ratings** (1–5) for tracks, albums and artists, per user and profile
    (`media_rating`, migration 0070), shown in the track list and on album and artist pages.
  - **Radio**: an endless-feeling mixed queue from an artist (*Artist radio*), from one track,
    from the whole library or from your favourites (4–5 stars). Similar artists by shared genres,
    never more than two tracks of the same artist in a row, 1-star tracks left out.
  - **Normalise volume** with ReplayGain / R128 tags (track gain, album gain within one album)
    and a **crossfade** of 2–10 seconds between tracks of different albums (*Sound* menu in the
    music bar).
  - New endpoints: `PUT /api/v1/media/ratings/{kind}/{target}`, `POST /api/v1/media/ratings/lookup`,
    `GET /api/v1/media/radio?mode=artist|track|library|favorites&seed=`.
- **Android / Android TV app 0.11.0**: a movie page (play or resume, score, genres, people,
  *On my list*, mark watched, *More like this*), library filters (watched, genre, decade, a
  person from a tap) and sorting by rating or random, *Random episode*, *On my list* and
  watched buttons per season and series, the new start page rows and *Surprise me*, and
  *Library radio*, *My favourites* and *Artist radio* in Music.
- **"Play X on Platform"** in Android Auto and with the Google Assistant: voice search plays a
  matching track, album or artist from your music libraries ("play music" without a name plays
  *Most played*). Android Auto also gets a search field. New endpoint
  `GET /api/v1/media/music/search?q=` (tracks by tag title/artist, albums, artists).
- **Photos like PhotoPrism**: favorites on the timeline (star in the viewer and the selection
  bar, filter *Favorites only*), an **archive** (`/fotos/archief`: archived photos leave the
  timeline and memories but stay in Files, albums and search), **title and description** per
  photo, **change the date taken** (one photo or many: shift by days/hours/minutes for a wrong
  camera clock, or set one moment; a date set by hand survives re-reading EXIF), a **lens**
  filter with suggestions for camera and lens, a **calendar** (`/fotos/kalender`), **folders**
  (`/fotos/mappen`, a folder as its own timeline) and a **slideshow** in the viewer (S).
- **Year in review** (`/fotos/jaar`): photos, videos and days per year, a chart per month, the
  busiest day, top places and people, and highlights (favorites first) with a slideshow.
- **Stacks**: a RAW file next to a JPEG or HEIC with the same name in the same folder is shown
  once on the timeline (badge *RAW*, download from the info panel).
- Photo filters for **shape** (portrait, landscape, square, panorama), **color** (dominant color
  or black and white, computed in the background from the thumbnails) and **title or
  description**; titles and descriptions also show up in Search as their own group.
- Migration 0071 adds the tables `photo_info` and `blob_color` (after 0070 of the Plex work).
- **Streaming** (plugin `streaming`, off by default): a *Streaming* page in Media with Stremio,
  Netflix, Prime Video, Apple TV, Disney+, YouTube, Spotify, Apple Music, Deezer, SoundCloud,
  Tidal and YouTube Music. Netflix and the other paid video services forbid embedding and only
  play with DRM on their own site or app, so they open in their own window (the Android app
  starts their own app, also on Android TV). Stremio Web and your own services are embedded when
  the server sees that the site allows it. *My players*: a link to a track, album, playlist,
  artist, podcast or video from Spotify, Apple Music, Deezer, SoundCloud, Tidal or YouTube
  becomes that service's own player in the page (stored per user, no migration). New endpoints
  under `/api/v1/streaming`; plugins can add frame origins with `frame_extra`. See
  `docs/streaming.md`.
- *Admin → About & updates* shows **New since X (up to Y)**: the release notes of every version
  between yours and the newest, oldest first, with the update button below.
- The update log is **live** during a self-update: it opens by itself and shows every 2 seconds
  what was added, also while the platform restarts. `GET /api/v1/updates/log?vanaf=<byte>` returns
  only the new lines (`offset`, `reset` when a new log started).
- Under ClusterForge the page also lists what **not** to do (update a single node, mix versions,
  skip the dump), so the cluster can't get damaged. Same list in *Updating*.
- **Crash reporter** (*Admin → Crash reporter*): keeps errors of the server (every `ERROR` log
  line, unhandled errors in requests, tasks and threads) and, optionally, unhandled errors in
  users' browsers, per node in `data_dir/crashreporter` (at most 500, repeats within a minute
  counted). Turn it on or off, view each crash with its traceback, copy it, export everything as
  `.txt` or `.json`, create a test crash, clear the list, and open a GitHub bug report with the
  issue template already filled in (version, installation and, per crash, the log). Tokens,
  passwords and secrets in URLs are removed before anything is stored. New endpoints under
  `/api/v1/crashreporter`.

### Changed
- Web: *Music → Listening* (statistics, smart playlists, ListenBrainz) loads only when you open
  it, the listen counter only with the first track, and the service worker no longer carries the
  list of all assets (`/sw-assets.json`): `sw.js` went from 9.0 to 2.1 KB gzip.

### Fixed
- Budget, Books (start date, monitoring) and Wanted used the container's date (UTC) instead of
  `PLATFORM_TIMEZONE`: between midnight and 1–2 AM local time they used yesterday.
- Sync: background dial tasks could be garbage-collected, and a second dial to the same device
  could start while the first was still running.

## [0.9.5] - 2026-12-19

### Added
- **DLNA media server** (plugin `dlna`, off by default): movies, series and music on TVs,
  receivers and apps that speak DLNA/UPnP, without an app of our own. SSDP discovery, a
  ContentDirectory with libraries → series → seasons → episodes and albums/artists/tracks,
  posters and covers, external `.srt` subtitles (also `CaptionInfo.sec` for Samsung) and
  direct play with byte-range seeking. One account's libraries, private networks only; needs
  host networking for multicast. See *Configuration → Plugins*.
- **Lyrics** (plugin `songteksten`, on by default): the music bar in the web app has a lyrics
  button. Timed lyrics (LRC) scroll along and highlight the line being sung; click a line to jump
  to it. Plain lyrics are shown as text. The lyrics come from an `.lrc` file with the same name
  next to the track (`01 - Title.flac` + `01 - Title.lrc`, case-insensitive, only if you may read
  that file too) or from the file's own tag (`LYRICS`, ID3 `USLT`, MP4 `©lyr`; often LRC too).
  New endpoint `GET /api/v1/media/lyrics/{node_id}`. The Android app has the same button in its
  music bar. The probe now keeps lyrics tags up to 16 kB (other tags stay at 500 characters);
  files probed before this keep their cut-off tag until they are probed again, and a cut-off tag
  is never shown.
- **Listening statistics and smart playlists** (Music → *Listening*): the web player and the
  Android app report a *listen* once you heard half of a track or 4 minutes (tracks of at least
  30 s; seeking does not count), stored per user and profile (`media_listen`, migration 0067).
  The tab shows listens, listening time and the top tracks, artists and albums for the last 7,
  30 or 365 days or all time, and three smart playlists: *Most played*, *Not heard in a while*
  (played at least twice, but not in the last 60 days) and *Recently added* (last 30 days).
  Play them, queue tracks or save them as a normal playlist. Also in Android Auto (folder
  *Smart playlists*). API: `POST/DELETE /api/v1/media/listens`,
  `GET /api/v1/media/listens/stats?days=`, `GET /api/v1/media/smart/{most_played|forgotten|recent}`.
- **Scrobbling to ListenBrainz** (optional, per user): link your ListenBrainz user token under
  Music → *Listening*. The token is tested first and stored encrypted; listens of your own
  profile made after linking are sent in the background (job `media.listenbrainz`, with
  MusicBrainz ids from the tags when present). A refused token pauses sending until you link
  again. `PLATFORM_LISTENBRAINZ_URL` points to a self-hosted ListenBrainz.
- **Podcasts plugin** (`podcasts`, experimental): subscribe to a podcast with its RSS feed address
  (or import an OPML file) in Music → Podcasts. New episodes are fetched every hour and, with
  *Download automatically*, the newest episodes you haven't heard yet are kept on the server
  (`data/podcasts`); a played one is removed again. *Continue listening* remembers where you
  stopped, per episode, across the web app, the Android app and Android Auto. Episodes that are
  not on the server are passed through by the server (the web app's CSP allows no other hosts).
  Feeds in the own network only for admins, as with calendar subscriptions. Migration `0068`.
- **Music recognition** (plugin `muziekherkenning`, off by default): a new tab Music → Recognize
  next to YouTube. *Listen* records up to 12 s with the microphone, or pick a file; the server
  asks AudD (free token, works with background noise) or AcoustID (free key, Chromaprint
  fingerprint made by the media worker). A found song plays right away when it is in your
  library, otherwise one click searches it in Music → YouTube (`?yt=`). History per user.
  *Discover* (Spotify-like): search an artist (MusicBrainz), see similar artists (ListenBrainz
  LB Radio, no key) and the most popular tracks (ListenBrainz token), and start a radio from your
  own library with the artist and similar artists. Covers come from the Cover Art Archive via the
  server. Keys in Admin → Plugins → Music recognition. Outbound hosts: `api.audd.io`,
  `api.acoustid.org`, `api.listenbrainz.org`, `musicbrainz.org`, `coverartarchive.org`.
- Media worker: `fingerprint` takes `fp_format` (`raw` or `base64`, the compressed form
  AcoustID expects).
- **Emulators** (plugin `emulators`, needs *Games*): play your own ROMs from a Games library in
  the browser with EmulatorJS 4.2.3: Game Boy (Advance), NES, SNES, Mega Drive/Master
  System/Game Gear, Nintendo 64, Nintendo DS, PlayStation and PSP (PPSSPP). A **Play** button
  on the Games page opens the player (`/emulator/`, cross-origin isolated for PPSSPP's threads).
  Saves and save states are stored in the library (`Saves/<player>/<game>/`, every save a new
  version); an optional own BIOS goes in `BIOS/`. Emulation runs on the player's device
  (WebAssembly + WebGL shaders), the server needs no GPU. No ROMs or BIOS are included. See
  `docs/emulators.md`.
- Plugins with a download can now consist of several archives (`Asset.parts`), as zip or
  `.tgz` (npm), each with its own sha256.
- **Phone link plugin** (`telefoon`, experimental, Communication → Phone), like KDE Connect.
  Link the Android app (0.10.0) and the phone's notifications appear at the bottom right of every
  page of the web app (dismiss, reply, or use one of their buttons), and as computer notifications
  in the desktop app (0.6.0). Control the phone from the web app: ring, its music and volume,
  clipboard, open a link, send a file (it downloads to Downloads; also right-click → *Send to
  your phone* in Files). Files from the phone go into the folder `Telefoon` (option *Folder for
  files*). *Remote*: every tab of the web app, the desktop app, the TV apps (webOS, Tizen) and the
  Android app's music are players that the phone or another tab controls (play/pause, previous,
  next, seek, volume) and can start something from Continue watching or an album. Notifications,
  players and commands are only kept in memory; the linked phones are in a new table, migration
  `0069`.

## [0.9.4] - 2026-12-18

### Added
- **Notifications in the apps**: `GET /api/v1/notifications` now also gives each notification's
  `text` (in the language of the request, as for ntfy), `priority` (1-5) and `push` (false for
  bell-only ones). The Android app (0.9.0) and desktop app (0.5.0) show them as native
  notifications, live via `/api/v1/events`, without the ntfy app.
- **Samsung TV app** (`apps/tizen`): a small Tizen app that opens the TV mode, like the webOS app
  for LG. TV mode now also understands the Tizen remote (Back 10009, Play/Pause 10252,
  Channel +/–) and closes the Tizen app with Back on the home screen.

## [0.9.3] - 2026-12-17

### Added
- **arm64 image**: `ghcr.io/jbogaert-labs/media` is now built for `linux/amd64` and
  `linux/arm64` (native runners, one multi-arch tag), so it runs on a Raspberry Pi 4/5 with a
  64-bit OS. The one-line installer accepts arm64. Not yet on arm64: the plugin *Translate (own
  engine)*.
- The one-line installers (`install.sh`, `install.ps1`) speak Dutch or English: the system
  language, or `INSTALL_LANG=nl` / `en`. With Dutch, a new `.env` gets `DEFAULT_LOCALE=nl`.
- Dutch versions of `SECURITY.md`, `CONTRIBUTING.md` and `tools/demo/README.md`.

### Changed
- Virus scan uses `clamav/clamav-debian:1.4`, the official multi-arch ClamAV image (the Alpine
  `clamav/clamav` is amd64 only); `CLAMAV_IMAGE` in `.env` overrides it. If ClamAV does not get
  ready after updating, remove its definitions once (`docker compose rm -sf clamav &&
  docker volume rm media_clamav-db`, then the update command): it downloads them again.

### Fixed
- **Version number**: 0.9.1 and 0.9.2 still showed 0.9.0 under *Admin → About & updates*. The
  release workflow now refuses a tag that differs from the version in the code.
- The Android app sends its language with every request, so error messages and reasons from
  the server are in the language of the app; the share folder is called "Shared from Android" on
  an English phone.
- English web app: "Your browser cannot play this video" instead of a Dutch text; the sample in
  the HTML editor tool follows the language.

## [0.9.2] - 2026-12-16

### Fixed
- **0.9.1 broke every page that shows a reason** (downloads, torrents, books, sport, OPNsense,
  navigation, notifications, Admin → Media, the translate tool): the routes answered 422
  "Invalid input at 'request'". The language dependency now resolves its `Request` annotation.
- Installer, self-update log and command line: without a language setting they stay **Dutch**,
  as before 0.9.1 (0.9.1 switched to English, which broke scripts and tests that read the
  output). English: `INSTALL_LANG=en`, `DEFAULT_LOCALE=en`, or (installer only) an English
  system language; the command line follows `PLATFORM_CLI_LANG` or `PLATFORM_DEFAULT_LOCALE`.
- CI: the Windows client publish step no longer fails on a non-ASCII arrow (cp1252); two stale
  tests follow the current behaviour (HSTS only with `PLATFORM_HSTS`, `ANALYSE_CPUS` in
  `compose.analyse-limits.yaml`); the first-load budget is 117.2 KB.

## [0.9.1] - 2026-12-16

### Fixed
- **Virus scan on a fresh install**: the one-line install had no ClamAV at all, so the plugin
  *Virus scan* always said the scanner could not be reached. `deploy/compose.yaml` now has a
  `clamav` service (compose profile `virusscan`); `install.sh`/`install.ps1` and the full install
  take `VIRUSSCAN=aan` (option or `.env`), and `VIRUSSCAN=uit` removes the container again.
- The error when ClamAV cannot be reached no longer has a Dutch cause in the English app.
- English app: the standard dashboards in *Insights* (names and tile titles), plugin install
  errors, errors when taking over tasks from Microsoft To Do, a slow overview in *Admin*
  ("no answer within … s"), unnamed diagram pages and the sample input of the Markdown, TOML
  and SQL tools were still in Dutch.
- The FTP server answers in English when the platform's default language is English, or after
  login when the user chose English.
- English app: stored reasons and errors are shown in English: failed background jobs
  (*Admin → Jobs*), YouTube conversions, downloads of films, series, torrents and books, skipped
  items of a media import, sport imports, OPNsense restores, navigation regions, the local
  translation engine, the camera recorder's status and errors, and the reason in notifications
  (app, push and email). The texts stay stored in Dutch; `api/app/vertaal.py` translates the
  known ones when the app asks in English.

### Changed
- **Installers in two languages**: `infra/single/install.sh` and the self-update log speak
  English or Dutch: `INSTALL_LANG=nl|en`, otherwise `DEFAULT_LOCALE` (environment or `.env`),
  otherwise the system language, otherwise English. Options also accept `on`/`off` next to
  `aan`/`uit`.
- **Command line in two languages**: `python -m app.cli` (and the status lines the installer
  shows) follows `PLATFORM_CLI_LANG`, otherwise `PLATFORM_DEFAULT_LOCALE`, otherwise English. The
  Dutch flags got English aliases (`--yes`, `--minutes`, `--to`, `--owner`, …) and a
  confirmation accepts "yes" as well as "ja".
- The READMEs of the apps, `infra/` and `tools/geo` and the client apps changelog are now in
  English, with the Dutch version next to them (`README.nl.md`, `CHANGELOG.nl.md`).

## [0.9.0] - 2026-12-14

First public release. Self-hosted files, office and media in one platform, on a single server
or a three-node cluster, in English and Dutch.

### Highlights
- **One-click updates** with backup and automatic rollback (*Admin → About & updates*).
- **Plugins** for everything beyond files and office; a plugin that is off costs nothing.
- **Quick start** with Docker Compose and a prebuilt image on GHCR, or the one-line installer.
- **English and Dutch**, per user, with a default language per installation.
- **No telemetry** and no defaults from the developer's own network.

### Added
- One-line install for Linux (`install.sh`) and Windows (`install.ps1`) from the documentation
  site, with a requirements check; the same command updates.
- *Admin → About & updates* has *Sponsor on GitHub* and *Buy me a coffee* buttons.
- Plugins that are not stable yet carry an *Experimental* label in *Admin → Plugins*.
- New README (English and Dutch) with screenshots from demo data.

- **Jarvis** (plugin `jarvis`, on top of the AI assistant): talk to the assistant hands free.
  Say "Jarvis" and ask; it understands Dutch and English, reads the answer aloud sentence by
  sentence and confirms changes with "yes" or "no". Own main tab, a microphone button in the top
  bar, and Android app 0.8.0 (tab, shortcut, *Media auto* tile, assist button). Speech runs on
  the new CPU-only speech service `infra/spraak` (whisper.cpp + Piper); nothing is stored.
- **Workouts**: muscles per exercise with a muscle map, supersets, RIR, progression rules,
  routine templates, weekly schedule with iCal, gym mode with rest timer and plate calculator,
  personal-record alerts, calendar, statistics, trophies, body measurements, progress photos,
  kg/lb and export. The wger import now also brings muscles, supersets, measurements and the
  photo gallery, and shows wger's counts next to the imported ones.
- **Nutrition** (plugin `voeding`): food diary with daily goals, foods from Open Food Facts or
  by barcode, nutrition plans with meals, overview, and import from wger.
- **Books**: everything Readarr still had. A settings page (quality with upgrade-until cutoff,
  sizes, metadata profile, release profile with required/ignored/preferred words, RSS sync,
  naming templates with preview, usenet via SABnzbd or NZBGet, import lists from Goodreads,
  Open Library and CSV exports, exclusions, status), remove with files and exclusion, more
  monitor options when adding an author, mass editor, merge books or authors, organize files
  with a preview, series view, cover view, extra filters, Wanted → better format, an iCal feed,
  and taking over Readarr's settings plus a compare step before turning Readarr off.
- **Books, reading and listening**: read EPUBs in the browser (contents, font size, light/sepia/
  dark, your place synced across devices; scripts and remote content stay out), open PDFs in
  the file viewer, listen to audiobooks in the music player (resume, 0.75×-2× speed), *My
  books* per user (want to read, reading, read, stopped, stars, dates, notes, books per year,
  import from Goodreads or The StoryGraph), an OPDS catalogue for e-reader apps (app password),
  send to your e-reader through the Mail plugin, and a notification when a monitored author has
  a new book.
- **About & updates** (plugin `updates`): version, commit and build date; new releases from a
  configurable GitHub source with their notes; one-click self-update with backup, health check
  and automatic rollback for installations without ClusterForge; exact ClusterForge steps when
  managed by ClusterForge; documentation link and an optional, modest "Buy me a coffee" link.
- Default language per installation (*Admin → Overview → Branding* or `PLATFORM_DEFAULT_LOCALE`);
  English when no language is known.
- Quick start with Docker Compose and a prebuilt image on GHCR (`deploy/`), release workflow,
  documentation site in English and Dutch (`docs/`, `mkdocs.yml`), `SECURITY.md`, issue templates.
- Demo data, screenshots and a short demo GIF made from an empty demo server (`tools/demo/`).
- Plugin system: almost every feature beyond files and office is a plugin that can be switched
  off (calendar, sport, live TV, YouTube, downloads, upscaling, subtitles, NAS protocols, insights,
  notifications, weather, navigation, assistant, cameras, chat and calls, and more).

### Changed
- Releases are published by hand in the GitHub web interface; the release workflow only builds
  the image (`release: published`).
- Documentation site moved to `docs/` with `mkdocs.yml` in the root, a new Security page, and
  publication through the organisation's documentation site.
- Licensed under the GNU Affero General Public License v3.0 (`LICENSE`).
- No defaults from the developer's own network: the Ollama address, the ntfy address and the
  default weather location are empty until set under *Admin → Plugins* (weather falls back to
  Brussels).

### Security
- The first admin account now needs a one-time setup code from the server console or log
  (`python -m app.cli setup-code`); the first visitor no longer becomes admin.

### Fixed
- The CPU limits of the media worker, office and faces follow the number of cores, so the media
  worker also starts on a 2-core machine; `install.sh` ends with exit code 3 and a list when a
  requested service did not start.
- Validation errors name the field and the reason (for example a reserved `.test` e-mail domain).
- A fresh installation starts in English unless the browser asks for Dutch.
- *Admin → Downloads* without Prowlarr shows an empty list of sites instead of a failed call.
- Requirements are based on measurements (about 400 MB RAM and 2.5 GB disk at rest) and split
  into "without optional parts" and "with everything"; the one-line installer checks the same.

### Upgrading
- From 0.8.x: back up first, then update as usual (*Admin → About & updates*, `install.sh`, or
  the ClusterForge steps on that page). No manual migration steps.
- After updating, fill in once under *Admin → Plugins* what used to have a default: the Ollama
  address (Assistant), the ntfy address (Notifications, ntfy for media) and the default weather
  location.

## [0.8.3] - 2026-11-24

### Added
- Account recovery with a reset code and `app.cli reset-account`, and fixes.

## [0.8.2] - 2026-11-24

### Added
- Cluster on PostgreSQL (Patroni) and SeaweedFS with faces and search by image; trusted reverse
  proxies (`PLATFORM_TRUSTED_PROXIES`).

## [0.8.1] - 2026-11-23

### Added
- Faces and search by image (the `analyse` container), on by default; models downloaded once.

## [0.8.0] - 2026-11-16

### Added
- Full-text search with OCR, EXIF/GPS, map with place names, duplicates; database safety copy
  before every update.

## [0.7.1] - 2026-11-03

### Added
- Sharing improvements, photos and media fixes.

## [0.7.0] - 2026-11-03

### Added
- Media: films, series and music with streaming, previews and the sandboxed media worker.

## [0.6.0] - 2026-11-02

### Added
- Office: editing documents in the browser with OnlyOffice Docs.

## [0.5.0] - 2026-10-28

### Added
- Files: folders, upload, sharing with people and links, versions, trash, WebDAV.

[Unreleased]: https://github.com/jbogaert-labs/homecloud-x/compare/v0.9.0...HEAD
[0.9.0]: https://github.com/jbogaert-labs/homecloud-x/releases/tag/v0.9.0
