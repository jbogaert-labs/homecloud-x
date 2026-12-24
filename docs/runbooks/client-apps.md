# Runbook: client apps (Android, desktop, webOS)

For users (family, friends) there is a short manual: `docs/handleiding-apps.md`.

For the administrator. How the apps get onto the platform, how updates work and what to do when
something fails.

## How an app gets onto /apps

1. A push to `apps/android/**` or `apps/desktop/**` starts the **Android app** or **Desktop app**
   workflow on GitHub. Every branch and PR builds, but only as an **artifact** under Actions
   (download to test).
2. Only a build of `main` or a tag `clients-v*` goes into the repo's `clients` release (14/12;
   before that the newest build of any branch won, and Android 0.7.2 from a work branch ended up on
   /apps). The asset's label is the version: `version` in
   `apps/desktop/src-tauri/tauri.conf.json`, for Android `versionName+versionCode` from
   `apps/android/app/build.gradle.kts` (e.g. `0.8.1+70`). `tools/release/clients_publish.py` never
   puts an older version over a newer one (Android: lower versionCode); then there is a warning in the
   run's log.
3. The platform fetches the release at start and every 6 hours (`app/client_fetch.py`, only in
   production) into `<DATA_ROOT>/apps/`. The versions are there in `versions.json`. Here too: a
   version older than what is already there is skipped (warning in the log).
4. `/apps` shows them with their version; `GET /api/v1/apps/versions` (without login) gives
   `{"android": "0.8.1+70", "windows": "0.4.0", …}` for the update check. The Android app only sees
   a higher versionCode as an update, and throws away a downloaded APK if it does not have a higher
   code than the installed app.

## Signing the desktop updates (minisign, 14/12)

Once, on your own computer (not in the repo):

1. `npx @tauri-apps/cli signer generate -w ~/.tauri/platform-updates.key` and choose a password.
   Keep the key and the password in your password manager: without them you can no longer sign
   updates the apps accept.
2. GitHub → repo → Settings → Secrets and variables → Actions:
   - **Secrets**: `TAURI_SIGNING_PRIVATE_KEY` = the content of `platform-updates.key`,
     `TAURI_SIGNING_PRIVATE_KEY_PASSWORD` = the password.
   - **Variables**: `PLATFORM_UPDATE_PUBKEY` = the content of `platform-updates.key.pub`.
3. A new build (push or tag) builds the key into the app and puts `<file>.sig` in the release.

From then on a desktop app with a key refuses every update without a valid signature (message "the
update was not installed", line in the log). Apps without a key (from before the first build with a
key) only check the sha256; they get the key with their next update. Key lost: make a new key, and
everyone installs the app once by hand from /apps.

## Channels: stable and test (14/12)

- **test** = the `clients` release: every build of `main`. On the platform in `<DATA_ROOT>/apps/`.
- **stable** = the `clients-stabiel` release: only tags `clients-v*` (those go to test too). On the
  platform in `<DATA_ROOT>/apps/stabiel/`.
- Each device chooses: Android on the Sync tab → *Updates* → *Receive test versions*, desktop in
  Settings → About this app. Default: stable.
- `versions`, `sha256` and `file` on `/api/v1/apps` take `?kanaal=stabiel|test` (without: test, like
  apps from before 14/12). If stable does not have an app, the platform gives the test one.
- /apps shows *Download stable version* next to *Download test version* as soon as there is a stable
  one.

Releasing a stable version: `git tag clients-v0.8.2 <commit> && git push origin clients-v0.8.2`. The
tag always builds (also without changes in apps/) and publishes to both releases.

Fetch right away instead of waiting for the 6-hour round: **/apps → Fetch newest apps**
(administrator), or `POST /api/v1/apps/refresh`.

## Updates in the apps

| App | When | What happens |
|---|---|---|
| Android | at start | the question once per version; download with DownloadManager to Downloads, the notification opens the installer |
| Windows | 1 min after start, every 6 h, tray "Check for updates" | download and start the installer; the app closes and comes back updated |
| Linux, macOS | same | download the .deb or .dmg and open it with the system |
| webOS | none | reinstall the .ipk with `ares-install` (the TV app only opens the platform's TV mode; the web app itself is always the newest) |

If the desktop app is not logged in for syncing, it opens `/apps` in its window.

Download check (Android 0.2.5, desktop 0.2.1): the apps first ask `GET /api/v1/apps/sha256` (without
login) and compare the download's sha256 with it. If it does not match, they throw away the download
and say so; retrying usually helps (half download). If it keeps failing: check that the file in
`<DATA_ROOT>/apps` is not half (a new fetch round with **Fetch now** on `/apps` replaces it). The check
protects against a damaged download, not against a fake platform: https takes care of that.

## Problems

**The Android app does not install over the previous one ("App not installed").** The APK is signed
with another key. From 0.2 the debug APK uses the fixed `apps/android/debug.keystore`; the switch from
0.1 to 0.2 requires removing the old app once (fill in login and sync settings again). For a real
release key: set `ANDROID_KEYSTORE_B64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS` and
`ANDROID_KEY_PASSWORD` as secrets in the repo; note that this is again a different key from the debug
key.

**An app has no version on /apps.** The asset in the release has no label (built before 0.2). After
the next build of that app the version appears by itself.

**The update check says nothing.** Check whether `GET /api/v1/apps/versions` mentions the app. Empty:
the platform does not have the file (see above, fetching) or fetches nothing in a test/dev environment
(`environment` is not `production`).

**Chromecast does not find the device or does not play.** The phone and the Chromecast must be on the
same network. The Chromecast fetches the stream from the platform itself: the address the app uses
(e.g. `http://192.0.2.10` or `https://media.example.com`) must be reachable for the Chromecast.
Behind Nginx Proxy Manager: do not remove the `Access-Control-Allow-Origin` headers of
`/api/v1/stream/`, and let OPTIONS requests through. Devices without Google Play services have no cast
button.

**No subtitles on the Chromecast.** The Chromecast fetches the `.vtt` itself
(`/api/v1/stream/<sid>/subs/<id>.vtt`), so CORS is needed there too. A subtitle the server is still
making (busy) does not go along; pick it again when it is ready (the app then starts a new session on
the cast).

**Music stops after a pause.** A stream session expires; the app tries once with a new session. If
that fails, press play again in the album.

**Offline progress does not reach the platform.** Only for films downloaded with 0.2.1 or later (a
`.json` next to the film). Download older downloads once more.

**Android TV: the app is not in the launcher.** From 0.2.10 the app has a banner and the TV category.
Install the APK with an app like "Downloader" or `adb install platform-android.apk` (Developer options
→ USB or network debugging on). Still not there: Settings → Apps → open HomeCloud-X. The remote's arrows
pick a poster (border around it); in the player OK or the arrows show the buttons. Long-pressing OK
(offline download) does not work on every remote.

**Subtitles too small or hard to read.** In the player: button top right (audio and subtitles) →
Subtitle style: size and "On a dark background" (0.2.9). The choice applies to this device, also for
offline films. Burned-in subtitles (image subtitles like PGS) do not follow the style: the server
draws them into the picture.

**Posters load slowly or are outdated.** From 0.2.11 the app keeps posters up to 250 MB in its cache,
separate from the signed address. A poster that changed on the platform has a new address and comes by
itself. Clearing the cache: Settings → Apps → HomeCloud-X → Storage → Clear cache (the login stays).

**After a new phone (backup restored) you have to log in again.** That is intended from 0.2.12: the
login does not go along in the Google backup, because its key stays on the old device. Older versions
could crash at start then; clearing data or reinstalling solved that.

**The next episode starts by itself.** After an episode the app counts down 10 s (0.2.15); "Cancel"
goes back to the series. An episode without a file is skipped.

**Desktop does not start at sign-in.** Tick "Start at sign-in" in the tray (0.2.2). Windows:
`reg query HKCU\Software\Microsoft\Windows\CurrentVersion\Run /v Platform`; Linux:
`~/.config/autostart/platform.desktop` (some light desktops do not read that folder); macOS:
`~/Library/LaunchAgents/org.platform.desktop.plist`. If the app was moved after switching it on, untick
and tick again (the path to the app is in it).

## Files in the apps (Android 0.2.44–0.2.53, desktop 0.2.9–0.2.13)

The apps use the same API as the website; there is nothing separate to switch on.

**An upload on Android stops or you see no notification.** From 0.2.48 an upload runs in a service of
its own (`UploadService`, foreground of type dataSync) with a notification "Uploading to the platform".
Without notification permission (Android 13+, the app asks once at the first upload) it just runs, but
without a notification: Settings → Apps → HomeCloud-X → Notifications. Android 15 limits dataSync to 6
hours per day; very large uploads (tens of GB) preferably via the website or the desktop app. A stopped
upload (cross) is not an error and leaves nothing half behind.

**A share link from the app.** Only the owner can *Share link*. The app makes a view link labelled
"Android"; without an expiry it returns an existing link without expiry and without password (no pile
of links). Revoking works in the app (*Revoke*) or on the website under Sharing. A link with a password
or an upload link you make on the website.

**Searching in Files does not find the text in a pdf.** The app uses `/api/v1/search`, like the
website: by name right away, in the text only once the index has read the file (admin → Search shows
how far the backfill is).

**Bin in the app.** Only view and restore. Permanently deleting (or emptying the bin) stays on the
website, because it cannot be undone.

**Desktop: log.** From 0.2.12 one file per day, the last 7, in the settings folder: Windows
`%APPDATA%\org.platform.desktop\logs`, Linux `~/.config/org.platform.desktop/logs`, macOS
`~/Library/Application Support/org.platform.desktop/logs` (window → *Open log*). It has the start,
rounds in which something changed, conflicts and errors, without tokens or passwords. The list of
conflicts in the window disappears on an app restart; the log keeps them.

**Moving, copying and versions in the app (0.2.54, 0.2.57).** Only the owner can move, and only within
their own files (as on the website); copying is also allowed to a folder shared with write permission
and then costs the quota of that folder's owner. Restoring a version keeps the current content as a
version itself.

**Open with another app (0.2.55).** The app fetches the file into its cache (folder `openen/`, only the
last file, up to 500 MB; larger goes to Downloads) and passes it read-only through a FileProvider. What
the other app does with it (e.g. saving) does not go back to the platform: use *Edit in the browser* or
upload again.

**Edit in the browser (0.2.58).** The button is only there if `GET /api/v1/office/status` says office
is on and the format (docx, xlsx, pptx) can be edited. The phone's browser opens `/bewerken/<id>`; if
that browser is not logged in yet, log in first (the app's login does not carry over to the browser).

**Thumbnails in Files (0.2.56).** From `/api/v1/previews`, like the website. A photo without a preview
(still busy, or the format cannot) shows an icon; the server makes the previews in the background
(admin → Background tasks).

**Desktop: something does not sync.** Check whether it matches a rule in `.platformignore` at the top
of the folder (0.2.10) or the fixed list (files starting with a dot or `~$`, `desktop.ini`,
`Thumbs.db`). What is skipped stays on both sides. If you remove a rule, everything that matched it
goes along in the next round (careful with e.g. `node_modules/`).

## Logging in via Authentik in the apps

Android 0.2.26 and desktop 0.2.4. The "Log in with …" button only appears when `GET /api/v1/auth/oidc`
gives `enabled: true` (set up in `/beheer`, the same settings as for the website). The app opens the
browser, you log in at Authentik, the platform sends the browser back to the app with a one-time code
(60 s), and the app exchanges it for its own tokens. Everything after that (refreshing, logging out,
devices) is as with a normal login.

**There is no button.** SSO is off, or the app talks to a platform without the server side. Check
`GET /api/v1/auth/oidc` in the device's browser.

**After logging in the browser hangs or says "cannot open page" (Android).** The return is
`platform://auth?…`. Causes:
- The app is older than 0.2.26 (no intent filter): update the app.
- Another app also claims `platform://`: Android then asks which app; choose HomeCloud-X.
- Some browsers (e.g. in a work profile) do not open custom schemes: make Chrome or Firefox the default
  browser and try again.

**After logging in the browser says "cannot connect to 127.0.0.1" (desktop).** The app waits at most 5
minutes for the return; after that the port is closed. Click the button again. A firewall or a proxy
in the browser that also sends `127.0.0.1` through the proxy blocks the return: add `127.0.0.1` to the
proxy's exceptions.

**The app says "Logging in via the browser failed".** The app got an `error=` back, or the code did not
work. The reason is in the return URL (`error=sso_…`) and in the platform's log:
- `sso_expired`: the login took longer than 10 minutes, or the start cookie was lost (a different
  browser than the one that started, or a private window). Try again.
- `sso_app`: the app code is older than 60 s, already used, or the verifier does not match. Try again.
  The code is signed with the platform's secret, so every cluster node accepts it; if it fails only in
  the cluster, check that all nodes have the same `jwt.secret`.
- `sso_unknown`, `sso_email`, `sso_group`, `sso_disabled`: as for the website (no account with this
  e-mail address, no verified e-mail address, not in the group, blocked).
- `sso_failed`: Authentik or the token is wrong. Check in `/beheer` whether discovery works and whether
  the redirect URI in Authentik equals the one in `/beheer` (`…/api/v1/auth/oidc/callback`).

**Authentik goes back to the wrong address.** The platform builds the redirect URI from the request's
address, or from `redirect_base` in the settings. Behind Nginx Proxy Manager: set `redirect_base` to
`https://media.example.com`, so Authentik does not send to an internal address. The return address to
the app does not need to be in Authentik: the platform does that itself.

**Logging in with a password keeps working.** If Authentik is down, use the platform's e-mail and
password (unless the administrator switches on "SSO only"; that does not exist yet).

## In the cluster (ClusterForge)

- **Which address in the apps.** At home the platform cluster's VIP or the name pointing to it; on the
  road `https://media.example.com` (Nginx Proxy Manager). Never the address of one node: after a
  failover that node no longer answers. The apps remember one address; whoever watches at home and on
  the road is best off using the https address everywhere (the Chromecast must be able to reach it too).
- **`/apps` and `versions.json`.** The apps are in `<DATA>/apps` (in the cluster
  `/srv/platform-data/apps`, on the shared mount). Only the node running the platform fetches them
  (every 6 hours, or **Fetch now** on `/apps`), so after a failover the other node sees the same files,
  versions and sha256. If a node sees no apps after a failover: check that the shared mount is mounted
  on that node (`ls /srv/platform-data/apps`). A download first goes to `.<name>.part` and then
  replaces the file; `manifest.json` and `versions.json` are saved (atomically) after every file. If the
  node dies in the middle of a round, the next round (on the new node) only fetches what was still
  missing. A leftover `.*.part` may be removed; the next round overwrites it anyway.
- **The TV app (webOS).** Every node makes the `.ipk` itself from `apps/webos` in the image (no shared
  folder needed); `/api/v1/apps/versions` gives the version, so the TV app says when there is a newer
  one.
- **Last round.** As an administrator `/apps` shows when the platform last fetched the apps and whether
  that failed (`GET /api/v1/apps/status`, from `status.json` in the shared folder).
- **Failover while watching or listening.** The stream sessions live in the app's memory. After a
  failover an old session gives 410 (or the connection drops briefly):
  - music (Android) tries once with a new session and plays on;
  - a film (Android 0.2.13 and later) starts a new session at the same position itself, up to 3 times
    ("Reconnecting…"); if that fails, an error with the **Retry** button. Older versions stop with an
    error; reopening continues at the saved position (the progress is in the database, to within
    ~10 s);
  - the Chromecast stops; cast again from the app.
- **Updating.** The apps themselves are not part of the cluster rollout: they come from the `clients`
  release on GitHub. A new platform version does not need a new app, unless the PR says so (e.g. a new
  route like `/api/v1/apps/sha256`; older apps then simply keep working without that feature).
