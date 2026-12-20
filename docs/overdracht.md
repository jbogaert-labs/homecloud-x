# Transfer (plugin `overdracht`): the Gokapi replacement

Request from Jonas (7-12): "next to convert is gokapi / a kind of WeTransfer: no limit on file
size, choose how many downloads + a log of it". Built ourselves as a plugin (feature, built in,
**on** by default). Migration 0048 (tables `transfer` and `transfer_log`), task
`app.overdracht:loop`, router `app/routers/overdracht.py`, web `web/src/overdracht/`.

## What it does

- **Send** (Files → Transfer → *Send files*): upload files or a whole folder and share a link
  `/o/<token>`. Per link: how many downloads (empty = unlimited), expiry date (1 day to 90 days or
  never), password, files to the trash afterwards, and a notification on every download.
- **No limit on file size**: resumable upload (tus, as in Files), but without
  `MAX_UPLOAD_BYTES`. Only your quota and the disk count.
- **Log**: every open, download (counts / resumed), zip, upload and wrong password, with time, IP
  address and user agent. Can be cleared per transfer.
- **Download page**: per file or everything as zip (counts as one download). A resumed download
  (Range beyond 0) and HEAD do not count. The maximum is atomic: two at once never give one too
  many.
- **Direct link** per file (Gokapi's hotlink): only without password, counts as a download.
- **Receive link** (*Create receive link*, Gokapi's File Request): someone without an account
  sends files to you, with a maximum number of files and GB, expiry date, password and message.
  The files arrive in Files → Overdrachten → Ontvangen.
- **Edit**: title, message, limits, expiry date, password; resetting the counter to 0 reopens an
  ended transfer. Adding files is possible in the transfer or simply in the folder in Files.
- An admin sees the transfers of all users with *Show everyone's*.

## Additions 13-12 (Gokapi and transfer.sh)

Request from Jonas (13-12): "does media also have everything transfer.sh / Gokapi have, and think
of extra features". Migration 0066 (columns in `transfer` and `transfer_log`, table
`transfer_link`).

- **QR code** of every link (own encoder in the browser, `web/src/overdracht/qrcode.ts`, tested
  against python-qrcode): this way the link of an encrypted transfer never goes to the server
  either.
- **End-to-end encryption** (`web/src/overdracht/e2e.ts`): AES-256-GCM in the browser, in chunks
  of 1 MiB (iv = 8 random bytes per file + sequence number; the last chunk is marked, so
  truncation is noticed). The key is only in the `#k=` part of the link and in the owner's browser
  (localStorage). Files are named `<random>.e2e` on the server; the real names are encrypted in
  `e2e_meta`. No zip, no direct link, no virus scan or preview (the server only sees encrypted
  bytes). Decryption happens while downloading: in Chromium straight to a file
  (showSaveFilePicker), elsewhere in memory.
- **Upload with curl** (like transfer.sh): `curl -u <e-mail>:<app password> -T photo.jpg
  https://<server>/api/v1/overdracht/curl/`, headers `Max-Downloads`, `Max-Days`, `X-Password`,
  `X-Title`. Answer: the link; `X-Url-Delete` removes it again (`curl -X DELETE`), with a key
  derived from the server secret.
- **Paste** (Ctrl+V) in the form: images, files or text (as a text file).
- **Log**: filter by kind, clear older than 2/7/14/30 days; column via (web, direct link, curl,
  SFTP, SMB, FTP, NFS) and which link per recipient.
- **Remember the last choices** per browser (number of downloads, expiry date, trash,
  notification, encrypt).

Extras (not in Gokapi):

- **Link per recipient** (`transfer_link`): each with a name and its own maximum; the transfer's
  maximum counts too. Both counters go up in the same transaction.
- **Only from these IP addresses or networks** (`allowed_ips`, CIDR, one per line).
- **Available from** (`available_from`): until then the link says "not available yet" (state
  "Waiting").
- **Bandwidth limit** per download (`rate_kbps`), also for the zip; Range keeps working.
- **Notifications**: a day before expiry (only for links running longer than two days) and when a
  transfer ends, next to the existing notification on every download or upload.

### Via the NAS protocols (SFTP, SMB, FTP, NFS)

*Also via SFTP, SMB, FTP and NFS* in a transfer creates an own login `o-xxxxxx` with a password
of 20 characters (shown once; argon2 in `nas_secret`, NT hash for SMB in `nas_nt`). That login
only sees the transfer's folder, as root and read only (`app/overdracht_nas.py`: `TransferVfs`
for SFTP/FTP, `TransferIdVfs` for SMB/NFS).

- Every time the content of a file is opened counts as a download (the same atomic UPDATE as on
  the web, log with via SFTP/SMB/FTP/NFS and notification). Reading the same file again from the
  same IP within 10 minutes does not count again (clients read in chunks).
- Expiry date, *available from*, IP addresses and the maximum apply too. After the last allowed
  file a running session may still finish that file, not new ones.
- SMB: `\\<host>\overdracht` (any share name gives the same folder) with the login. NFS has no
  password: `mount <host>:/o-xxxxxx` only works when the transfer has IP addresses, and only from
  those addresses.
- Not for receive links and not for encrypted transfers (422). *New password* creates a new
  login; *Turn off* erases it.
- LAN only: the NAS ports are not open to the outside (docs/nas-protocollen.md).

## How it is built

The files are ordinary files in Files (`Overdrachten/<title> (date)`), so deduplication, quota,
virus scan, previews and the trash come along by themselves. A receive link uploads via an
ordinary upload link (table `share`, label "Overdracht: …") that only the plugin knows: its token
never goes outside, the page uses the transfer's token. The key of the public page is the same
kind as that of `/s/<token>` (12 hours, expires with the password), but belongs to the transfer.

Every minute the task closes expired or used-up transfers; with *files to the trash* the folder
goes to the trash (until it is emptied). The log stays until you delete the transfer. Access log
lines mask `/o/<token>` and the direct link.

## Gokapi versus Transfer

| Gokapi | Here |
|---|---|
| Number of downloads, days, unlimited | yes (expiry date freely chosen) |
| Password | yes (argon2, with lockout against guessing) |
| Hotlink | direct link per file |
| Sharing: copy, mail, QR, share menu | copy, mail, QR, the phone's share menu |
| Folder or several files, drag | yes (subfolders stay) |
| Deduplication | yes (blobs) |
| Edit, replace, delete | yes; replace = in the folder in Files |
| Download without counting | the owner opens the folder in Files |
| File Requests (title, max files/size, expiry date, note) | receive links |
| Log (download, upload, ...) | per transfer, with IP and user agent |
| Users, roles, API keys, OIDC | the platform's (app passwords, SSO) |
| QR code | yes (in the browser) |
| End-to-end encryption | yes (13-12) |
| Paste from the clipboard | yes (13-12) |
| Clean up log older than x days | yes (13-12) |
| Download limit via SFTP/SMB/FTP/NFS | yes (13-12, own login per transfer) |
| S3 | deliberately not: the files are ordinary platform files (SeaweedFS with copies, quota, virus scan); SeaweedFS speaks S3 itself |

transfer.sh: upload with curl, Max-Downloads, Max-Days and the delete URL are in (13-12).

## Off

Plugin off = no routes (`/api/v1/overdracht…` 404), no task, no tab; links give 404. The files
stay in Files and the tables stay; turning it on brings everything back.
