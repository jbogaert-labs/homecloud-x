# External storage (plugin `extern`)

As of 8-12-2026 (bugfix round 1: SMB 3.1.1, fetching shares, SMB error codes). Wish from Jonas:
in Files a tab next to *Shared with me* to connect to SMB, (S)FTP and NFS, store the connection
and see and edit the files as in Files, within the permissions you have on the server.

This is the **client side**. The servers (the platform itself as NAS) are the plugins `nas-*`
(docs/nas-protocollen.md).

## What it can do

- **Connections** per user: SMB (Windows shares, Samba, TrueNAS, Synology), SFTP, FTPS (explicit
  TLS), FTP and NFSv3. Name, server, port, share or export, start folder, user, (domain),
  password, for SFTP also a private key, for NFS uid and gid. **Test** before saving; a connection
  can be **read only**.
- **Browse** in Files → *External storage*: open folders, breadcrumb, size and date.
- **Open** (images, pdf, video with seeking via Range, …) in a new tab, **download**, **edit text
  files** (up to 2 MB) and a **new text file**.
- **Upload** from the PC, **new folder**, **rename**, **delete** (also folders with content; on
  the server itself, so without trash: the web app says so).
- **Copy to Files** (files and folders, with content; if it already exists, the old content
  becomes a version) and **from Files to here** (a folder or file).
- Permissions: what the server allows (the login on the server), plus *read only* per connection.
  Guests do not have the tab.

## How

| Kind | How | Remark |
|---|---|---|
| SMB | **own** SMB2/3 client (`app/extern/smb.py`): dialects 2.0.2, 2.1, 3.0, 3.0.2 and **3.1.1** (8-12: preauth integrity SHA-512, keys from the preauth hash); NTLMv2 in SPNEGO; signing (HMAC-SHA256 / AES-CMAC); encryption (AES-128-GCM with 3.1.1, AES-128-CCM with 3.0.x) when share or session requires it; **empty share = the whole server** (Jonas 7-12): `/` shows the disk shares via srvsvc NetrShareEnum on IPC$, `/<share>/…` works in that share | no Kerberos |
| SFTP | asyncssh (the same library as the server `nas-sftp`) | the server key is remembered the first time; afterwards the connection refuses another one (like `ssh`) |
| FTP/FTPS | ftplib (standard library) in a thread; MLSD, otherwise LIST (unix and DOS) | FTPS: certificate fingerprint remembered before the password goes; plain FTP sends the password unencrypted |
| NFS | **own** NFSv3 client over TCP (`app/extern/nfs.py`), AUTH_SYS | MOUNT port via the portmapper (111), otherwise the same port as NFS. An unprivileged LXC cannot mount: the app speaks NFS itself |

- Connections are in the setting `extern` (per user), the password and key encrypted with AES-GCM
  from the app secret (like mail and ntfy). **No table, no migration.** The password never goes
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

See the header of `api/app/routers/extern.py`. Tests: `api/tests/test_extern.py` (all four kinds
against the own NAS servers) and `api/tests/test_extern_samba.py` (against a real Samba, SMB 2.1,
3.0.2 and 3.1.1 with encryption, hosts deny, IPC$ refused, fetching shares via the API; only when
`smbd` is present). `e2e/test_extern_shares.py`: the form with Fetch shares and the error code with
the tip.

## Not (yet)

- WebDAV as a kind (possible later: the same shape); S3.
- Opening Office documents directly on the server in OnlyOffice: first *Copy to Files*, edit
  there.
- Sharing a connection with other users (each user makes their own).
