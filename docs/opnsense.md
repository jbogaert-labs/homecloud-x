# OPNsense (plugin `opnsense`)

As of 7-12-2026. Request from Jonas ("other things to move over"): "ability to export the config
and import it into the opnsense system". Built as a plugin: export the config of the OPNsense
firewall and keep it with versions, compare, import and restore.

## What it does

Page **/opnsense** (menu **Network → OPNsense**), admins only:

- **Connection**: address, the firewall's name, the last and next backup, an error of the last
  attempt. Buttons **Back up now**, **Test connection** and **Settings**. Not set up yet: the
  three steps to create an API key.
- **Versions** (newest first): when, how (Scheduled, By hand, Imported), the last change in
  OPNsense (time, user, description from `<revision>`), size, note. Per version: **Download**, and
  in the menu **Compare with the previous**, **Restore…**, **Download encrypted…**, **Save in
  Files…** (folder OPNsense, with or without password), **Pin**, **Note…** and **Delete…**.
- **Import export…**: a `config.xml` from your computer or from Files, also an encrypted export
  (with the password). The same config twice = one version.

An unchanged config gives no new version: OPNsense sets a new `<revision><time>` on every change,
so the same sha256 really is the same config.

## Setup (Admin → Plugins → OPNsense)

| Option | Default | What |
|---|---|---|
| `url` | | the address as you open the web interface, e.g. `https://192.168.1.1` |
| `api_key`, `api_secret` | | the API key of a user in OPNsense |
| `verify_tls` | off | verify the certificate (off: also with OPNsense's self-signed one) |
| `interval_hours` | 24 | a backup every so many hours; 0 = by hand only |
| `keep` | 60 | keep this many versions; pinned ones do not count and always stay |

The API key in OPNsense: **System → Access → Users → (user) → API keys → +**. OPNsense gives a
file with `key` and `secret`. The user needs the privilege **Diagnostics: Configuration History**
(`api/core/backup/*`), and **Diagnostics: Reboot System** to reboot via the API after restoring.
Whoever gives the user the privilege "System: Deny config write" can take backups but not
restore.

## How

The OPNsense API (Basic auth with key and secret):

| What | Request |
|---|---|
| test connection | `GET /api/core/backup/providers` |
| the config now | `GET /api/core/backup/download/this` (older OPNsense: `GET /api/backup/backup/download` of the plugin os-api-backup) |
| OPNsense's own history | `GET /api/core/backup/backups/this` |
| back to a version from that history | `POST /api/core/backup/revert_backup/<config-…xml>` |
| reboot | `POST /api/core/system/reboot` |

**Restoring** works in two ways:

1. **Via the API**: when OPNsense still has the version in its own history (`/conf/backup`). The
   platform finds it by the time from `<revision><time>` (OPNsense names the file
   `config-<time>.xml`). Then OPNsense reboots (checkbox, on by default), so everything uses the
   restored settings.
2. **Full, with user name and password**: OPNsense has no API to upload a whole config. This does
   what **System → Configuration → Backups → Restore configuration** in the web interface does:
   log in (with the CSRF token from the page), then the form of `diag_backup.php` with the file.
   Works for every version, also on a freshly installed OPNsense (address and login are filled in
   when restoring, e.g. `https://192.168.1.1`, `root`). The password is not stored. OPNsense's own
   history stays (the checkbox "Flush local configuration history" is not sent); "Keep console
   settings" and "reboot" as in OPNsense itself. With TOTP for that user: code and password as you
   type them in OPNsense.

**Encryption.** In the database (`opnsense_backup.content`, migration 0055) the XML is compressed
and encrypted (AES-GCM, key from the app secret via HKDF): the config contains password hashes,
VPN keys and certificates. An encrypted export (download or in Files) has OPNsense's own format
(`---- BEGIN config.xml ----`, AES-256-CBC, PBKDF2-SHA512 100000): OPNsense restores it with the
checkbox **Decrypt** and the password. Import also knows the older format from before 21.7 (md5,
without PBKDF2).

**Scheduled.** The task checks every 5 minutes whether it is time (one node at a time in the
cluster). After an error again after an hour; on the first error of a series the admins get a
notification "Reservekopie mislukt (OPNsense: …)" with a link to /opnsense.

## Code

- `api/app/opnsense/config.py`: validation (`<opnsense>`, DOCTYPE and entities refused),
  encrypting like OPNsense, storing encrypted, comparing (unified diff).
- `api/app/opnsense/client.py`: the OPNsense API and restoring via the web interface.
- `api/app/opnsense/backup.py`: storing, cleanup, the state (setting `opnsense_state`), the task.
- `api/app/routers/opnsense.py`: `/api/v1/opnsense/*` (admins only).
- `web/src/opnsense/`: the page.
- Tests: `api/tests/test_opnsense.py` (against a fake OPNsense, also the web interface, and the
  same format as `openssl enc`), `e2e/test_opnsense.py`.

Not tested against a real OPNsense (the sandbox has none): Jonas tests.
