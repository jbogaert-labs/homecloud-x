# External storage (plugin `extern`)

As of 8-12-2026 (bugfix round 1: SMB 3.1.1, fetching shares, SMB error codes). Wish from Jonas:
in Files a tab next to *Shared with me* to connect to SMB, (S)FTP and NFS (WebDAV since
22-12-2026), store the connection
and see and edit the files as in Files, within the permissions you have on the server.

This is the **client side**. The servers (the platform itself as NAS) are the plugins `nas-*`
(docs/nas-protocollen.md).

## What it can do

- **Connections** per user: SMB (Windows shares, Samba, TrueNAS, Synology), SFTP, FTPS (explicit
  TLS), FTP, NFSv3 and WebDAV (Nextcloud, ownCloud, Apache, a NAS). Name, server, port, share or export, start folder, user, (domain),
  password, for SFTP also a private key, for NFS uid and gid. **Test** before saving; a connection
  can be **read only**.
- **Browse** in Files → *External storage*: open folders, breadcrumb, size and date.
- **Open** (images, pdf, video with seeking via Range, …) in a new tab, **download**, **edit text
  files** (up to 2 MB) and a **new text file**.
- **Upload** files and whole folders from the PC (also by dropping them), **new folder**, **rename**, **delete** (also folders with content; on
  the server itself, so without trash: the web app says so).
- **Copy to Files** (files and folders, with content; if it already exists, the old content
  becomes a version) and **from Files to here** (a folder or file).
- A **queue** for everything that is copied or uploaded, which continues after an interruption
  (see below), **compare** a folder with one in Files, **change permissions** (SFTP, FTP, NFS) and
  **import the sites of FileZilla**.
- Permissions: what the server allows (the login on the server), plus *read only* per connection.
  Guests do not have the tab.

## How

| Kind | How | Remark |
|---|---|---|
| SMB | **own** SMB2/3 client (`app/extern/smb.py`): dialects 2.0.2, 2.1, 3.0, 3.0.2 and **3.1.1** (8-12: preauth integrity SHA-512, keys from the preauth hash); NTLMv2 in SPNEGO; signing (HMAC-SHA256 / AES-CMAC); encryption (AES-128-GCM with 3.1.1, AES-128-CCM with 3.0.x) when share or session requires it; **empty share = the whole server** (Jonas 7-12): `/` shows the disk shares via srvsvc NetrShareEnum on IPC$, `/<share>/…` works in that share | no Kerberos |
| SFTP | asyncssh (the same library as the server `nas-sftp`) | the server key is remembered the first time; afterwards the connection refuses another one (like `ssh`) |
| FTP/FTPS | ftplib (standard library) in a thread; MLSD, otherwise LIST (unix and DOS) | FTPS: certificate fingerprint remembered before the password goes; plain FTP sends the password unencrypted |
| NFS | **own** NFSv3 client over TCP (`app/extern/nfs.py`), AUTH_SYS | MOUNT port via the portmapper (111), otherwise the same port as NFS. An unprivileged LXC cannot mount: the app speaks NFS itself |
| WebDAV | httpx (`app/extern/webdav.py`); `webdavs` is https, `webdav` is http | a certificate the system trusts is checked by name, any other is remembered the first time and pinned; Digest when the server offers it, otherwise Basic; redirects are not followed; an upload cannot continue halfway |

- Connections are in the setting `extern` (per user), the password and key encrypted with AES-GCM
  from the app secret (like mail and ntfy). No table for the
  connections; the queue has one (`extern_transfer`, migration 0077). The password never goes
  back to the browser.
- Errors become fixed codes (`extern_auth`, `extern_unreachable`, `extern_host_key`, …): never
  the server's text in an answer or log. For SMB two fixed names are added, in `params`:
  `nt_status` (e.g. `STATUS_LOGON_FAILURE`, `STATUS_ACCESS_DENIED`, `STATUS_BAD_NETWORK_NAME`)
  and `step` (`connect`, `negotiate`, `login`, `shares`, `share`). The web app shows them under
  the message ("SMB code STATUS_LOGON_FAILURE, at login"), with a tip on what to check on the
  server.
- A link to open or download is valid for 10 minutes and belongs to one path
  (`POST /api/v1/extern/{id}/link`); the response has `Content-Security-Policy: sandbox`.
- A small pool keeps a connection open for 60 s after use, so browsing is fast.

## Transfer queue

Uploading, copying to Files and copying from Files all go through one queue
(`api/app/extern/transfers.py`, table `extern_transfer`). It runs on the server, so it goes on when
the page is closed and after a restart. In a cluster one node at a time works through it.

- **At once**: three files by default (Admin → Plugins → External storage, *Files at once*), at
  most two on the same connection. A folder becomes a list of its files when its turn comes, at
  most 10,000 per action.
- **Pause, resume, try again and remove**, per file or all together. What is done stays in the list
  for a week, or until *Clear finished*.
- **If it already exists**: overwrite, only if it differs or is newer, skip, or give a new name.
- **Continue halfway.** An upload goes on from what is already on the server, if that is really the
  half file: when the server still has what stood there before, it starts again. A download is
  collected in the data folder and only goes to Files when it is complete. In both directions the
  source must not have changed in the meantime. After an upload the size on the server is checked.
- **From the browser** a file first comes to the platform in pieces of 8 MB, and then goes to the
  server. If the network drops, sending goes on by itself. If the page was closed halfway, choose
  the same file again and it continues; what is not completed within three days goes away.
- **Errors**: when the server cannot be reached it is tried again after 10 s, 30 s, 2 min, 10 min
  and 30 min. If the server refuses the login, everything on that connection stops, so the account
  does not get locked.

## Comparing folders

*Compare* puts the open folder next to a folder in Files, with or without subfolders. Differences
are found by size, or by size and date (more than a minute apart; a copy gets the date of copying,
so by date a copied file is newer). Choose lines, or *Select what is missing or older*, and send them
in one direction through the queue. Nothing is deleted.

## FileZilla

*Import sites from FileZilla* reads the file of File → Export, or `sitemanager.xml`. Folders become
part of the name and existing connections stay as they are. "Use explicit FTP over TLS if available"
becomes FTPS; for a server without TLS change the kind to FTP. With a master password in FileZilla
the passwords cannot be read: fill them in once. Implicit FTPS, S3 and the other cloud services of
FileZilla Pro are listed as not imported.

## SMB: fetching shares and errors (TrueNAS)

For SMB the form has the button **Fetch shares** (`POST /api/v1/extern/shares`, with the data
from the form; when editing with the stored password). Like Dolphin with `smb://user@server/`: the
server gives its disk shares (via IPC$, with the same login), you choose one or *Whole server*.
Hidden shares (`name$`) are not listed.

| Message (code) | Step | What it is | Check |
|---|---|---|---|
| The server refuses the login (`extern_auth`, usually `STATUS_LOGON_FAILURE`) | login | user or password wrong | TrueNAS: a local user with *Samba Authentication* on; set the password once more if SMB was turned on later (TrueNAS only stores the SMB hash then); leave domain empty |
| The server closes the connection right away (`extern_closed`) | negotiate | *hosts allow* / *hosts deny* of the SMB service: Samba sends a negative NetBIOS session and closes, before login | allow the platform's IP address (or empty the list), firewall |
| The server does not give its list of shares (`extern_no_share_list`) | fetching the share list | IPC$ or srvsvc refused (e.g. *hosts allow* on IPC$, or a user without rights on the list) | fill in the share name yourself |
| This share does not exist (`extern_no_share`, `STATUS_BAD_NETWORK_NAME`) | opening the share | typo in the name | Fetch shares |
| The server refuses this (`extern_denied`, `STATUS_ACCESS_DENIED`) | opening the share | the share refuses this user | ACL of the share and the folder, *hosts allow* of the share |

A server that only allows 3.1.1 (Samba with `server min protocol = SMB3`, which Samba reads as
3.1.1; also a strict TrueNAS or Windows) works since 8-12; it did not before. Tested against a
real Samba with only 3.1.1 and encryption required (`api/tests/test_extern_samba.py`,
`e2e/test_extern_shares.py`).

## NFS and the "secure" port

A Linux NFS server refuses connections from a source port above 1023 by default. The app tries a
low port, but does not run as root. So set `insecure` on the export on the server
(`/etc/exports`), or in TrueNAS **Allow non-root mount** in the NFS service. NFS has no password:
the server trusts the platform's IP address (and the uid/gid from the connection).

## API

See the headers of `api/app/routers/extern.py` and `api/app/routers/extern_transfers.py`. Tests: `api/tests/test_extern_transfers.py` (the queue, comparing, permissions, FileZilla and WebDAV),
`api/tests/test_extern.py` (all four kinds
against the own NAS servers) and `api/tests/test_extern_samba.py` (against a real Samba, SMB 2.1,
3.0.2 and 3.1.1 with encryption, hosts deny, IPC$ refused, fetching shares via the API; only when
`smbd` is present). `e2e/test_extern_shares.py`: the form with Fetch shares and the error code with
the tip.

## Not (yet)

- S3 as a kind, implicit FTPS (port 990), and a speed limit.
- Copying directly from one server to another: go through Files.
- Opening Office documents directly on the server in OnlyOffice: first *Copy to Files*, edit
  there.
- Sharing a connection with other users (each user makes their own).
