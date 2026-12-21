# The platform as NAS: SFTP, FTP, SMB and NFS

As of 1-12-2026, thread "Build the plugin system". Wish from Jonas: use the platform itself as a
NAS via SMB, NFS and (S)FTP, with users and permissions in /beheer, **each protocol its own
plugin** (docs/plugins.md).

## Principles

- **The same files as in the app.** No second storage: every protocol works on the user's tree,
  via the same functions as /api/v1/files and WebDAV (`app/routers/files.py`). Quota, versions
  (overwriting keeps the old one as a version), trash (deleting goes there), search, previews and
  live updates thus work by themselves.
- **Login** with the e-mail address and an **app password** (Account → App passwords), like
  WebDAV. The normal password does not work: with 2FA that would be a back door.
- **Permissions per user and per protocol**: off, read, or read and write, in **Admin → NAS**. By
  default nobody has access: turning it on opens a port, access you give deliberately.
- **Plugin off = zero cost**: no port open, no code loaded (guideline 1). The protocols are
  **off** by default; the shared plugin **NAS access** (permissions, the page in /beheer) is small.
- **LAN only.** Nginx Proxy Manager only forwards HTTP; you do not open these ports to the
  internet.

## The plugins

| Plugin | Port (in the container) | How | Work | What ClusterForge must do |
|---|---|---|---|---|
| `nas` NAS access | – | permissions (setting `nas_access`), Admin → NAS, the shared file layer `app/nas/vfs.py` | small | nothing |
| `nas-sftp` SFTP | 2222 | asyncssh (library, pure Python) in the API process; host key in DATA_ROOT/nas | ±1 day | publish port 2222 |
| `nas-ftp` FTP and FTPS | 2121 + passive 30000-30009 | own asyncio server; FTPS (AUTH TLS) with the platform's certificate | ±1 day | publish 2121 and 30000-30009 |
| `nas-nfs` NFS | 2049 (MOUNT and NFS together, TCP) | **own** NFSv3 server in user space (the kernel's nfsd cannot run in an unprivileged LXC) | ±3-4 days | publish 2049/tcp |
| `nas-smb` SMB (Windows shares) | 445 | **own** SMB2 server (dialect 2.1, signed) in the API process; no Samba, no FUSE | ±1-2 days | publish 445/tcp |

### SFTP (first)

The most useful and safest: one port, encrypted, works with WinSCP, FileZilla, Cyberduck,
`sftp`/`sshfs` on Linux and macOS, and Android file managers. SFTP only: no shell, no port
forwarding, no scp.

### FTP and FTPS

For old devices (scanners, cameras, media players). FTPS with explicit TLS; plain FTP only when
you turn it on (passwords unencrypted). Passive mode with a fixed, small port range.

### NFS

The kernel's NFS server needs privileges an unprivileged LXC does not have. Therefore an own NFSv3
server (`app/nas/nfs.py`: RPC/XDR, MOUNT and NFS on the **same** TCP port) working on the same
file layer. NFS has no passwords: access goes per **IP address or subnet → platform user** (the
plugin setting **Clients**, one line per client: `192.168.1.0/24 jonas@…`), with the permission
from Admin → NAS access (read, or read and write). Mounting without portmapper and without lockd:

    mount -t nfs -o vers=3,proto=tcp,port=2049,mountport=2049,mountproto=tcp,nolock \
        <server>:/ /mnt/platform

`<server>:/` is that client's only user; otherwise `<server>:/<e-mail address>`. Writes go to a
temporary file first and appear in Files after COMMIT (or `sync`), or after 3 s without writing;
overwriting keeps the old content as a version, deleting goes to the trash.
**Proxmox and plain `mount` (bug 6 of 6/12).** Proxmox checks an NFS storage with `showmount -e`
and mounts without options: the client first tries NFSv4 (the server answers PROG_MISMATCH 3..3)
and then looks up MOUNT and NFS v3 via the **portmapper** (port 111, TCP and UDP). The server
therefore has its own portmapper (PMAP v2 GETPORT/DUMP, RPCBIND v3/v4 GETADDR/DUMP) and **NLM**
(lockd, program 100021) that allows every lock, so mounting without `nolock` works. Plugin
settings: **Portmapper port** (111, 0 = off) and **External address** (the IP clients use, e.g. the
VIP; behind Docker the app only sees its own address). A client with one user can mount
`/platform`. In Proxmox: Datacenter → Storage → Add → NFS, server = the VIP, export `/platform` (or
`/<e-mail address>`), NFS version 3. Auth is AUTH_SYS (Proxmox's root); access goes per IP in
**Clients**.

Symlinks and hard links do not exist. Windows: Windows' NFS client works too, but SMB is handier
there.

### SMB

First idea: Samba in an own container on a FUSE view (with `/dev/fuse` in the LXC). Built is an
**own SMB2 server** (`app/nas/smb.py`, dialect 2.1), like NFS: nothing extra in the LXC, only port
445. Windows 10/11, macOS and Linux speak 2.1. Every message is **signed** (HMAC-SHA256; Windows 11
requires it); it is not encrypted (SMB 3), so LAN only.

- **Login (bug 5 of 6/12)**: as user name the e-mail address, the name (display name, e.g.
  `Jonas`) or the part before the @ (only when that matches exactly one account). As password the
  **normal password**: on every successful login on the website (and on a password change) the
  hook `password_verified` stores the NT hash, bound to the current password hash; a new password
  or a reset invalidates the old one. An app password works too (below).
- **Login**: NTLMv2 (`app/nas/ntlm.py`) with the e-mail address and an **app password**. SMB does
  not send the password itself; therefore the server also stores the NT hash when an app password
  is created (hook `app_password_created`, setting `nas_smb`), but only when the plugin is on. An
  app password from before turning it on thus does not work for SMB: create a new one. No separate
  SMB password needed.
- **Share**: `\\<server>\platform` (Windows: Explorer → Map network drive), macOS
  `smb://<server>/platform`, Linux
  `mount -t cifs //<server>/platform /mnt/platform -o username=<e-mail>,vers=2.1`.
- Case does not matter (like in Windows). No named streams, no oplocks; CHANGE_NOTIFY reports
  nothing (Explorer refreshes on F5). The share list (`\\<server>` without share) does not work:
  use the full path.
- Writes go to a temporary file and appear in Files on close; overwriting keeps the old content
  as a version, deleting goes to the trash.
- **Printers** (plugin `printserver`, 13-12): a printer with SMB on is also a print share
  `\\<server>\<name>` (hook `smb_printer`); what is written into it goes to CUPS as a job on close.
  The printer says who may print, not NAS access. See `docs/printserver.md`.
- In Docker the server listens as an ordinary user on 445: that is allowed in a container with its
  own network (Docker sets `ip_unprivileged_port_start=0`). With `network_mode: host` it is not;
  then choose another port in the plugin and forward 445 to it.

## Shares (plugin nas-shares)

Plugin **Share via NAS** (`nas-shares`, requires `nas`) turns one own folder into a separate share
with its own name, so you do not have to mount the whole tree.

- Create: right-click an own folder in Files → *Share via NAS…*, or the button *Share via NAS* on
  an own library in Media or Games. The name is suggested from the folder name (`Mijn films` →
  `Mijn-films`), made unique and may be changed.
- Storage: setting `nas_shares` (no migration). API `/api/v1/nas/shares` (list, `/for/{map}`,
  create, delete); the admin sees all shares.
- SMB: `\\<host>\<name>` gives a tree with that folder as root; `..` cannot get out.
- NFS: `mount <host>:/<name>`; `showmount -e` shows the shares. Permissions stay the user's (NFS
  login + access to the folder).
- SFTP/FTP know no shares: the dialog shows the folder's path in the ordinary tree.
- Option *Shares only*: SMB and NFS then only offer the shares, no longer the whole tree.
- Host in the paths: NFS's option *External address*, otherwise the web page's host name.
- More options (13-12, `PATCH /api/v1/nas/shares/{id}`): **expiry date** (after that SMB and NFS no
  longer give the share; an existing NFS mount stays until it mounts again), **read only** (also
  for whoever has write permission; via NFS a handle cannot enforce it per share, so only mountable
  by whoever has read permission only) and **IP addresses or networks** that may mount (CIDR, one
  per line).
- A maximum number of downloads via the NAS goes with a transfer (*Also via SFTP, SMB, FTP and
  NFS*, docs/overdracht.md): an own login `o-xxxxxx` that only sees that folder and counts every
  download.
- WebDAV sync of a folder is already in the plugin *Nextcloud apps and WebDAV*.

## ClusterForge and the firewall

- The platform stack must publish the ports of the plugins you use; the keepalived VIP covers them
  by itself (the app listens on all addresses). Publishing a port without the plugin being on
  costs nothing: nothing listens then.
- The firewall: these ports only from the LAN.
- Single install: `infra/single/compose.yaml` publishes 2222 (SFTP; `SFTP_PORT` in `.env` chooses
  the host port), 2121 (FTP; `FTP_PORT`), 30000-30009 (passive FTP), 2049 (NFS; `NFS_PORT`) and
  445 (SMB; `SMB_PORT`). For NFS the host port must equal the one in the mount options; SMB must be
  445 on the host (Windows knows no other port).
- FTP behind Docker NAT: fill in the **External address** at the plugin (the server's IP or the
  VIP), otherwise PASV gives an internal address. EPSV (most modern clients) does not need it.

## Order

1. `nas` + `nas-sftp` (one PR).
2. `nas-ftp`.
3. `nas-nfs`.
4. `nas-smb`.
