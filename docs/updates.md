# About & updates (plugin `updates`)

As of 13-12-2026. Request from Jonas: under Admin a page with the version, a check for new
releases (GitHub Releases, source configurable for the later public organisation) with their
notes, updating with one click for installations **without** ClusterForge, a link to the
documentation and a modest "Buy me a coffee". Since 14/12 two buttons: "💖 Sponsor on GitHub" and
"☕ Buy me a coffee".

## Where

**Admin → About & updates** (`/beheer/over-updates`), only for admins and only when the plugin is
on (on by default). Settings: **Admin → Plugins → About & updates**.

| Option | Default | What |
|---|---|---|
| Release source | `jbogaert-labs/homecloud-x` | `owner/repo` or the address of the repo on GitHub |
| GitHub API address | `https://api.github.com` | only different for GitHub Enterprise |
| Show pre-releases | off | releases marked "pre-release" |
| Documentation | empty | empty = the `docs` folder of the source on GitHub |
| ClusterForge address | empty | only in the cluster: link at "Managed by ClusterForge" |
| Sponsor on GitHub | `https://github.com/sponsors/Jonasz1996` | button at the bottom (Jonas 14/12); empty = no button, never a pop-up |
| Buy me a coffee | `https://buymeacoffee.com/jbogaertlabs` | button at the bottom, with the sentence "Buy me a coffee if you want to keep receiving updates, new features and projects." (NL: "Koop me een koffie als je updates, nieuwe features en projecten wil blijven ontvangen."); empty = no button |

Releases without a version number (e.g. `clients` with the apps) and drafts are not shown. A
release is "newer" when its tag (`v1.2.3`, semver) is higher than the app's version.

## Version, commit and build date

- Version: `app.__version__`.
- Commit: `PLATFORM_COMMIT`. ClusterForge already sets it (the Version from the Specification).
- Build date: `PLATFORM_BUILD_DATE`.
- Without that environment (the single install) the app reads `<data>/updates/versie.json`,
  written by install.sh: the commit of `/opt/platform/src` and the moment of the first build of
  that commit (`/opt/platform/.versie`, one line per commit). Not via the app's environment: then
  a plain `docker compose up -d` would recreate the app.

## With ClusterForge

`PLATFORM_MODE=cluster`: the page shows **"Do not update from here: this installation is managed
by ClusterForge"**, no button (the API refuses too: `409 updates_managed`), and the exact steps
in ClusterForge with the tag and branch of the newest release filled in. The menu paths come from
ClusterForge `main` (13-12): Databases → platform → Dumps → Dump now; Clusters → cluster →
Specification → Edit… → Version → Apply; Commands → Update platform / Platform back (script
address → Save; Run… on all nodes). ClusterForge updates itself with its own self-update; nothing
changes there.

## Without ClusterForge: the self-update

The app cannot drive Docker (and should not be able to). Therefore:

1. install.sh puts down `/opt/platform/zelfupdate.sh` and two systemd units:
   `platform-zelfupdate.path` (watches `<data>/updates/aanvraag.json`) and
   `platform-zelfupdate.service` (oneshot, root). Then it writes `<data>/updates/updater.json`
   (with the git remote); without that file the page shows no button. Off: `ZELFUPDATE=uit`.
2. **Update** in the page only writes a request with a **tag**, and only a tag that is among the
   releases. The code always comes from the server's git remote, never from an address from the
   app. A tag is checked with `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$` (no options or paths).
3. `zelfupdate.sh`:
   1. **prepare**: `git fetch --tags`; the tag must exist and build on the current version (never an older
      one), otherwise *aborted* (nothing changed). With a file `$PLATFORM_ROOT/update-signers`
      (owned by root, the `allowed_signers` format of `ssh-keygen`) the tag or its commit must
      also be signed with one of those keys;
   2. **backup**: `.env` and the current commit to `$PLATFORM_ROOT/backup/zelfupdate-<time>/`
      (owned by root), a full copy of `platform.db` (sqlite3 backup via the running app) to
      `<data>/backup/zelfupdate-<time>/`; the last 3 are kept. The script reads and writes
      everything in `<data>` as the app user (uid 10001, `setpriv`), never as root;
   3. **update**: install.sh **of the new version** with `PLATFORM_SRC_REF=<tag>` (install.sh
      also makes its ordinary backup itself);
   4. **check**: `/health` must answer within 3 minutes and the code must be on the tag;
   5. **roll back** on an error in 3 or 4: stop the app, restore `.env` and `platform.db`, run
      install.sh of the previous commit. If that fails too: *failed*, the backup stays.
4. The state is in `<data>/updates/status.json`, the log in `<data>/updates/laatste.log`; the page
   shows both (every 5 s during an update).

After a self-update `/opt/platform/src` is on a fixed tag (detached). An ordinary
`curl … install.sh | bash` puts it back on the branch.

Test: `infra/single/tests/test_zelfupdate.sh` (job infra): success, rollback after an error and
after a failed check, a rollback that itself fails, an unknown and an invalid tag, cleanup. API:
`api/tests/test_updates.py`.
