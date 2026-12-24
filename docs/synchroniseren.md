# Sync (plugin `sync`)

As of 7-12-2026. Wish: a tab *Sync* in Files that replaces Syncthing, with all
functions Syncthing has now and what is also handy for our cloud. Choice: **compatible with
Syncthing**. For Syncthing the platform is an ordinary device, so you link the Syncthing on your
PC, the Syncthing app on your phone or a NAS with Syncthing to it without installing anything new.
The own desktop client stays WebDAV.

## What it can do

Like Syncthing:

- **Device ID** of the platform, with a **QR code** for the phone app. An admin can **take over
  the ID of an existing Syncthing** (cert.pem and key.pem): then the devices already linked to
  that Syncthing connect to the platform from then on, without changing anything on those
  devices.
- **Devices**: add with their ID (with name and addresses: `dynamic` or `tcp://address:port`),
  pause, **auto-accept folders**, remove. An unknown device that connects lands in the list as
  **pending** (add or ignore). Devices found by **local discovery** in the network are listed too.
- **Folders**: any folder from Files, or a new one in `Synchroniseren/<name>`. Type **send and
  receive**, **send only** (with *Override changes*) or **receive only** (with *Revert local
  changes*). Sharing with several devices, folder ID, **ignore patterns** in the shape of
  `.stignore` (`*`, `**`, `?`, `[a-z]`, `{a,b}`, leading `/`, `!`, `(?i)`, `(?d)`, `//`), extra
  scan with an interval, **pull order** (random, alphabetical, smallest, largest, oldest or newest
  first), **ignore deletes**, how many **conflict copies**, pause. A folder a device offers
  appears at the top: accept (new or onto an existing folder with the same ID) or ignore.
- **Blocks**: only what changed goes over the wire (blocks of 128 KiB to 16 MiB, verified with
  SHA-256). Renaming and moving send nothing again. LZ4 compression from the other side is read.
- **Conflicts** like Syncthing: the newest change wins, the other stays as
  `name.sync-conflict-YYYYMMDD-HHMMSS-<device>.ext`. The tab shows all conflict copies (open or
  throw away).
- **Untrusted devices**: share a folder **encrypted** with a device you do not trust, such as a
  server elsewhere. In the folder form, tick *Encrypted* under that device and choose a password.
  The device only gets encrypted names, contents and dates; it accepts the folder as *Receive
  Encrypted*. Another trusted device that shares the folder with it using the **same password**
  reads everything again. Keep the password safe: the platform stores it (sealed with the app
  secret) but does not show it again, and without it nobody can read the files on that device.
- **Speed limits** for sending and receiving, in KiB/s: for all devices together (plugin settings)
  and per device (device form). The strictest one counts, also on your own network.
- **State**: per folder up to date, scanning, syncing (with percentage), out of sync or error;
  global and on the platform (files, folders, size), what is still to pull, errors per file, last
  scan and pull moment, **recent changes** (who, what, when). Per device: connected or not,
  address, program and version, since when, speed, total received and sent, how far each folder
  is.

Extra for our cloud:

- The files are simply in **Files**: search, previews, sharing, OnlyOffice, photos and music work
  on them right away.
- **Versioning** without `.stversions`: an overwritten or deleted file is in the **versions** and
  in the **trash** of Files.
- A change in Files (web, WebDAV, apps) goes to the devices **right away**: the platform hears it
  itself, without file watcher or delay. The interval scan is only an extra check.
- Per **user**: every user links their own devices and folders; the **quota** also applies to what
  comes in. No limit on the size of a file. Guests do not have the tab.
- Works in the **cluster**: one engine (own advisory lock in PostgreSQL); the other nodes forward
  connections on the port to that node, so the VIP always works.

## Setup

1. **Admin → Plugins → Sync**: turn it on. Settings: *Port* (22000), *Device name* (HomeCloud-X),
   *Address for your devices* and *Local discovery*. The tab shows the address to the users.
   Empty = automatic `tcp://<VIP>:<port>` (grey in the field), with as VIP the first one known:
   `PLATFORM_LAN_ADDRESS` (ClusterForge sets it to the platform's VIP), the *External address* of
   NAS-NFS or NAS-FTP, or the IP in the address bar when you open the platform via its IP (a
   domain name not: that goes via Nginx Proxy Manager, which does not pass port 22000). If you
   want something else, fill it in yourself, e.g. `tcp://192.168.1.145:22000` (more addresses
   with a comma).
2. Publish the port: single install `infra/single/compose.yaml` (`SYNC_PORT`, default
   22000/tcp); in ClusterForge 22000/tcp on the platform stack (LAN only, or via a port forward if
   phones from outside must be able to connect).
3. Files → **Sync**: copy the device ID or scan the QR code.
4. On the device in Syncthing: *Add device* with that ID and as address the address from step 1.
5. On the platform the device appears as pending: add it. Then share a folder from the device
   (accept on the platform) or add a folder on the platform and tick the device.

Local discovery (UDP 21027) only works when the platform is directly in the network (host
network). In Docker with a bridge network the broadcasts do not get through: then fill in the
fixed address on the device. The platform does not need to know the device's address (leave
`dynamic`): the device connects itself.

## Moving from an existing Syncthing

- **Keep the same device ID** (recommended when many devices are already linked): turn off the
  old Syncthing and take over its `cert.pem` and `key.pem` in the tab (at the bottom, admin only).
  On the devices you then only change the address to that of the platform (if it was `dynamic`,
  fill it in now).
- Put the files in Files first (e.g. via the NAS import), then add the folder with **the same
  folder ID** and choose that folder. What is already equal is not sent again: only the index goes
  over the wire.
- Or a **new ID**: add the platform on each device as a new device.

## How

| Component | File |
|---|---|
| Certificate, device ID (SHA-256 of the certificate, base32 with Luhn characters) | `api/app/sync/ident.py` |
| TLS 1.2/1.3 with mutual, self-signed certificates (pyOpenSSL, ALPN `bep/1.0`) | `api/app/sync/tls.py` |
| BEP v1: Hello, ClusterConfig, Index/IndexUpdate, Request/Response, Ping, Close (own protobuf) | `api/app/sync/proto.py`, `conn.py` |
| Encrypted sharing (scrypt, HKDF, AES-SIV, XChaCha20-Poly1305) | `api/app/sync/crypt.py` |
| Speed limits | `api/app/sync/limit.py` |
| LZ4 blocks from the other side | `api/app/sync/lz4.py` |
| Index per folder and device (version vectors, sequence, blocks) | table `sync_file`, `api/app/sync/store.py` |
| Scanning, global version, pulling, conflicts | `api/app/sync/folder.py` |
| Reading and writing in Files (blobs, versions, trash) | `api/app/sync/fs.py` |
| Engine: listening, connecting, discovery, state | `api/app/sync/engine.py` |
| API | `api/app/routers/sync.py` (see the header) |
| Tab | `web/src/sync/SyncPage.tsx` |

- An encrypted folder never goes out in the clear. The platform announces it with a token made from
  the password; when the device has it as a normal folder, or with another password, nothing of it
  is sent or taken over and the tab says why. A changed password breaks the connection first. When
  the stored password can no longer be opened (another app secret), the folder stops for that device.
- Tables (migrations 0053 and 0080): `sync_device`, `sync_folder`, `sync_file`, `sync_remote`. The engine's
  state is in the setting `sync:status` every 3 s; ignored devices and folders in `sync:ignored`.
- Plugin off = the engine stops, no routes, no JS. The tables and the certificate
  (`DATA_DIR/sync/`) stay.
- Tests: `api/tests/test_sync.py` (components and API) and `api/tests/test_sync_syncthing.py`
  (against a **real Syncthing**: linking, offering a folder, files both ways, large file,
  changing, renaming without resending, deleting, conflict, encrypted via an untrusted device to a
  third one and back, speed limits; only when `syncthing` is present,
  `SYNCTHING_BIN` picks another). Tested with Syncthing 1.27; 2.x speaks the same protocol.

## Not (yet)

- Global discovery (discovery.syncthing.net), relays, NAT traversal and QUIC: connecting goes over
  TCP to a fixed address or via local discovery.
- Introducers.
- The platform as the untrusted device: keeping a folder for someone else that it cannot read
  itself. Such an offer is shown, but cannot be accepted.
- Symlinks, owner and permissions of files: Files does not know them. A symlink from a device is
  not taken over and is listed under the folder's errors.
