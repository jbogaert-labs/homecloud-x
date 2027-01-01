# Updating

## Releases

Versions follow [semantic versioning](https://semver.org): `MAJOR.MINOR.PATCH`. Every release has
notes on GitHub and in [`CHANGELOG.md`](https://github.com/jbogaert-labs/homecloud-x/blob/main/CHANGELOG.md).
*Admin → About & updates* shows your version (with commit and build date), checks for new
releases and shows their notes.

![About & updates](assets/screenshots/updates-en.png)

## One click (full install, without ClusterForge)

Open the release under *Admin → About & updates* and press **Update to vX.Y.Z**. Then:

1. a backup of the database and settings is made;
2. the new version is built and started (the platform is away for a few minutes);
3. a health check runs;
4. if anything fails, the previous version and the backup are restored automatically.

At the top, *New since …* lists the release notes of every version between yours and the newest,
oldest first, with the button below. During the update the page shows each step and the log
**live** (every 2 seconds whatever was added, also while the platform restarts). The work is done by a small service on the host
(`platform-zelfupdate.path`) that only accepts a version tag; the code always comes from the git
source of your server.

By hand, the same as before: run the install script again (newest version), or pin a version with
`curl … | PLATFORM_SRC_REF=v0.10.1 bash`.

## One-line install

Run the same command again; your `.env` and data are kept:

```bash
curl -fsSL https://docs.jbogaert.be/homecloud-x/install.sh | bash
```

On Windows: `irm https://docs.jbogaert.be/homecloud-x/install.ps1 | iex`. By hand: `docker compose pull && docker compose up -d`
in the folder with `compose.yaml` (`/opt/media`). One-click updating in the app is part of the full
install. To stay on one version, put `PLATFORM_IMAGE=ghcr.io/jbogaert-labs/media:0.10.1` in `.env`
(from 0.10.2 on the tags also exist with a `v`, such as `v0.10.2`).

## With ClusterForge

**Do not update from the platform**: the page shows "Managed by ClusterForge" and hides the button.
The page lists the exact steps with the newest tag filled in:

1. *Databases → platform → Dumps → Dump now*, and wait until the dump is good.
2. *Clusters → your cluster → Specification → Edit… → Version*: the tag → *Apply*.
3. *Commands*, the commands *Platform bijwerken* (update) and *Platform terug* (roll back): the tag in the script address → *Save*.
4. *Commands → Platform bijwerken → Run…* on all nodes. If it says `NOG NIET KLAAR` (not done yet), run it again.
5. Reload the page with Ctrl+Shift+R.

Don't do this, or you can damage the cluster:

- don't update a single node (no `install.sh`, `zelfupdate.sh`, `git pull` or
  `docker compose pull` on a node itself);
- don't run nodes with different versions together: a new version can update the database
  (migrations), and an old node then writes data in a shape that no longer fits;
- don't skip the dump: without a dump there is no way back if a migration goes wrong.

Back to the previous version: *Commands → Platform terug* on the whole cluster. ClusterForge
updates itself with its own self-update.
