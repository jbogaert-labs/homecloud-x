# Receiving VaultX snapshots (plugin `vaultx`)

Request from Jonas (6-12): "Receiving side for the encrypted read-only sync of Vault-X (notes +
vault), aligned with the Vault-X project." The protocol comes from VaultX itself
(`vaultx/docs/media-sync.md`, client `backend/app/services/media_sync.py`); media follows it.

Plugin `vaultx` (integration, **off** by default: without a token nobody can send). No migration,
no task; files in `data_dir/vaultx` (`<id>.vxsnap`, `<id>.json`, `viewer.html`). If the platform
cannot create that folder (in the cluster `/data` belongs to root), it uses
`data_dir/plugins/_data/vaultx` and says so once in the log; `platform-bijwerken.sh` creates the
folder beforehand with the right owner.

## Setup

1. Admin → Plugins → VaultX snapshots: on, *Token for VaultX* = a long random token
   (`openssl rand -hex 32`), optionally *Largest snapshot (MB)* (default 1024).
2. VaultX → Integrations → Sync with media: URL `https://media.example.com`, the same token and a
   passphrase. *Send to media now*.
3. Media → More → VaultX: the snapshots (time, instance, version, counts, size), **Open viewer**
   and **Download newest**.

## Protocol (`/api/vaultx-sync/v1`, `Authorization: Bearer <token>`)

| Method | Path | Answer |
|---------|-----|----------|
| `PUT` | `/snapshots/{id}` (`YYYYMMDDTHHMMSSZ`, octet-stream) | `201 {id, size, sha256}`; 422 without `VXSNAP1` header or when `X-VaultX-Sha256` does not match; 413 above the limit |
| `GET` | `/snapshots` | `{snapshots: [{id, size, sha256, created_at, instance, head}]}`, newest first |
| `GET` | `/snapshots/{id}` or `/latest` | the blob |
| `DELETE` | `/snapshots/{id}` | 204; 404 if it is gone; 409 for the newest |
| `PUT` | `/viewer` (text/html, ≤ 20 MB) | 200 |

Every attempt is in the platform log (`platform.vaultx`): `VaultX-snapshot ontvangen: snapshot
<id> (<n> bytes) (van <ip>)` or `VaultX-snapshot geweigerd: ongeldig token (… van <ip>)`, also
`geen token`, the reason of a 413/422 and `opslaan mislukt: <fout>` on a 500. The token itself
never goes into the log. The same failure within a minute is logged only once. The VaultX page
shows the last attempt (time, success or the error; setting `vaultx_last`).

Media only reads the unencrypted header (`format`, `created_at`, `instance`, `version`, `schema`,
`counts`); the rest is AES-256-GCM with a key from the VaultX passphrase.

## The viewer

- `GET /api/v1/vaultx` (logged in, not the guest) gives signed addresses (10 minutes) for the
  viewer and the newest snapshot.
- The viewer is HTML from VaultX. Media serves it with `Content-Security-Policy: sandbox
  allow-scripts allow-downloads …`: it runs in its own (opaque) origin and cannot reach the
  platform session. In its meta tag `vaultx-snapshot-url` media puts a signed address of the
  newest snapshot (with `Access-Control-Allow-Origin: *`).
- Decryption happens in the browser (passphrase, account, master password); media sees nothing.

Not built: `/vaultx/` as a fixed address without login (VaultX' doc mentions it); the page
`/vaultx` in the app opens the viewer after logging in.
