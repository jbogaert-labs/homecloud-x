# Browser (plugin `chromium`)

Request from Jonas (7-12): a built-in Chromium browser, so he can continue in the same browser
session from anywhere, with the option to go full screen like the Proxmox console.

## Structure

- **Container** (`infra/browser`): one Chromium that keeps running, with picture, sound, mouse and
  keyboard over a WebSocket to your own browser (Selkies, in the image
  `lscr.io/linuxserver/chromium`, pinned tag). Tabs, logins, cookies and downloads are in
  `/config` and are kept. Port TCP 3000, LAN only, with basic auth. Around Chromium there is a
  desktop with a taskbar and Thunar as file manager, and Chromium loads your own extensions from
  the folder Extensies (Jonas 8-12, see *Files and NAS* and *Own extensions*).
- **Platform**: plugin `chromium` (category integration, **off** by default, admins only).
  Options: *Own address* (`address`, e.g. `https://browser.example.com`), *Address of the
  container* (`url`, e.g. `http://192.168.1.150:3000`), *User* and *Password* (the container's
  basic auth).
- **Page** **More → Browser** (`/browser`): the container's state (works, password wrong, does not
  answer, not set up) and the button **Open browser**, which opens the browser on the own address,
  in an own window over the whole screen (see Usage).

## Why an own address

Chromium runs in the container without its own sandbox (like every linuxserver desktop), and the
page you see (the Selkies client) comes from the container. If it were under the platform's
address, a hole in Chromium, or a hijacked container, could use the platform API as you via your
logged-in window. On an own address (a different origin) that is not possible: the platform's
login, cookies and storage cannot be read there.

- On the own address the platform only answers for the browser. No API, no platform pages: the
  middleware `OwnHosts` sends every request for that host name to the plugin's hook `own_host`,
  and the tunnel (`app/office/tunnel.py`) does the same for the WebSocket.
- Logging in goes with a ticket: **Open browser** asks the platform for a ticket (valid 1 minute,
  usable once), the own address exchanges it for a cookie `platform_browser` (HttpOnly,
  SameSite=Strict, Secure, 12 hours, only for that address).
- Every 15 seconds the platform checks again: logged out, session revoked, no longer admin or
  disabled, then the browser closes, also an open WebSocket. After 15 minutes without traffic the
  WebSocket closes by itself; the browser keeps running.
- The platform forwards everything with the container's basic auth (you never see it yourself).
  It lets no cookies for other addresses through, and downloads always go as a file (never as a
  page on the own address).
- The own address may never be the platform's address: Admin → Plugins refuses that, otherwise you
  lock yourself out.

## Setup

1. The container: see `infra/browser/README.md` (password, own address, `docker compose up -d`),
   or in ClusterForge with the table there.
2. Nginx Proxy Manager: a new Proxy Host for the own address to **the platform** (the same target
   as `media.example.com`, not to the container), **Websockets Support** on, a certificate. The
   platform must trust NPM (`PLATFORM_TRUSTED_PROXIES`, see `docs/runbooks/office.md`); for office
   that is already the case.
3. Admin → Plugins → **Browser (Chromium)**: turn it on and fill in the four options.
4. Menu **More → Browser** → **Open browser**.

## Usage

- **An own window over the whole screen**, like the Proxmox console (Jonas 8-12): a pop-up window
  without tabs or toolbar, as large as the screen without taskbar, on the screen where the
  platform is open. Chromium's picture adapts to that window.
- **Real full screen**, also without title bar: the button in the browser's side panel (Selkies,
  left), or F11. Another window may not turn that on for you; hence this step. The side panel also
  has the clipboard, the files (fetch Chromium's downloads, upload files), an on-screen keyboard
  and the picture and sound settings.
- **The same session everywhere**: opening again, also on another device, shows the same Chromium
  with the same tabs. Two windows at once see the same screen, like the Proxmox console.
- **Printing** in Chromium goes via your own browser to your own printer (Selkies' print queue).
- No GPU: watching video in this browser costs CPU time of the machine with the container.

## Files and NAS

Request from Jonas (8-12): a file manager in the browser, to connect the NAS (SMB) and save there,
and to be able to install his own extension (VaultX Invuller).

- **Desktop**: around Chromium is Selkies' desktop (`BROWSER_DESKTOP=true` in `.env`, on by
  default): a taskbar, a menu at the bottom left and ordinary windows, without terminal and
  without command line. Chromium always opens maximised there. `BROWSER_DESKTOP=false` gives only
  Chromium, as before (then without Thunar).
- **Thunar** (menu bottom left) is the file manager. The image does not have it: the script
  `infra/browser/init/50-bestanden.sh` adds it at every start when it is missing (`thunar`,
  `thunar-archive-plugin`, `xarchiver`, `7zip`, `gvfs-backends`). The first start of a new
  container therefore takes ±1 minute longer and needs internet; without internet the browser
  starts normally, without Thunar.
- **The NAS**: in Thunar Ctrl+L and e.g. `smb://192.168.1.203/media` (also `sftp://` and
  `davs://`). GVFS speaks SMB itself: no mount and no extra privileges for the container. Thunar
  asks for user and password, and again after a container restart (there is no keyring).
  Addresses in `BROWSER_NAS` (separated by spaces, without password) are bookmarks in Thunar's
  sidebar.
- **Saving to the NAS**: Chromium saves in Downloads; then drag or copy it to the NAS in Thunar.
  Directly from Chromium's save dialog to the NAS is not possible: that needs a FUSE mount in the
  container (`/dev/fuse` and `SYS_ADMIN`), and a Chromium without sandbox deliberately does not get
  those privileges. If you want it anyway (not tested): mount the share on the machine itself (e.g.
  on the Proxmox host, as a bind mount in the LXC, writable for `PUID`) and add a volume in
  `compose.yaml`, e.g. `- /mnt/nas:/config/NAS`.
- **Downloads** (`/config/Downloads`) is the shared folder: uploads from the side panel land in
  it, Chromium's downloads too, and the side panel (Files) shows them
  (`SELKIES_FILE_MANAGER_PATH`).
- Extracting **zips**: right-click the zip in Thunar (xarchiver; also 7z and tar).

## Own extensions

- Put each unpacked extension in the folder **Extensies** (`/config/Extensies/<name>/manifest.json`,
  or one folder deeper, as a zip sometimes extracts). Chromium loads them at every start, without
  developer mode (`/etc/chromium.d/platform-extensies`, from the init script). A name with spaces
  is fine.
- A new extension: close Chromium and open it again via the menu at the bottom left (or restart
  the container).
- E.g. VaultX Invuller: download the zip in the browser (or upload via the side panel), extract it
  in Thunar to Extensies, open Chromium again, pin the extension in the toolbar (puzzle piece, pin)
  and sign in with your vault.
- The same folder always gives the same extension ID. An extension's settings and storage are in
  the profile in `/config` and are kept, also in a new container (tested: a counter in
  `chrome.storage.local` continued over a restart and over a new container).
- Loading via `chrome://extensions` (developer mode, Load unpacked) also works and is also kept,
  as long as the folder is in `/config`.
- Removing an extension: delete its folder from Extensies and open Chromium again.

## Problems

- *The window was blocked*: allow pop-ups for the platform, or choose **Open in this tab**.
- *Log in via the platform first* on the own address: open the browser via **More → Browser**; a
  link from earlier has expired after 1 minute.
- The window keeps connecting or drops right away: Websockets Support is not on in NPM, or
  `PLATFORM_TRUSTED_PROXIES` misses NPM (then the platform sees http where the browser sends https,
  and refuses the WebSocket).
- State *password wrong*: user and password in the options are not the container's
  (`BROWSER_USER`, `BROWSER_PASSWORD`).
- State *does not answer*: the container is not running or the address is wrong (`http://`, port
  3000; https with the self-signed certificate of port 3001 does not work).
- *No Thunar in the menu*: the container had no internet at start (Debian package sources);
  `docker compose logs browser` shows `browser: ... installeren lukte niet`. Restart the container.
- *Extension does not load*: `manifest.json` is not in `Extensies/<folder>` (or one folder
  deeper), or Chromium was already running; close it and open it again via the menu.

## Deliberately not

- No browser per user: there is one session, admins only.
- No iframe in the platform: the platform's CSP stays fixed, and the own address is exactly the
  separation.
- No FUSE or mounts in the container (see *Saving to the NAS*): the NAS goes via Thunar.
- Updating Chromium itself goes with a new image tag (`CHROMIUM_VERSION`), like the other
  containers; the platform does not do that.
