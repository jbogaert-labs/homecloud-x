# Runbook: office

Office is OnlyOffice Docs (the "DS") in the container `platform-office-1`, next to the platform.
What it is and how to switch it on and off is in `infra/single/README.md` (Office). This runbook
covers updating, rolling back, unsaved work, the load and checking the LXC.

Everything below happens in the container's (the LXC's) Console, as root. `dc` is the function
from the README (Handy commands): `docker compose` with exactly the files of the install script.
The install script is always the newest version:

```bash
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/homecloud-x/main/infra/single/install.sh | bash
```

Below it is called simply "the script"; a setting goes in front, like `curl … | OFFICE=uit bash`.
As long as 0.6.0 is not yet on `main`, use the branch address and `PLATFORM_BRANCH`, as in
`infra/single/README.md` ("From 0.5.0: office is added (0.6.0)").

## Behind a reverse proxy (from 0.8.2)

If Nginx Proxy Manager (NPM) or another proxy handles the certificate and talks http to the
platform, the platform must trust the proxy. Otherwise the editor's tunnel sees a connection over
http while the browser sends `Origin: https://…`: the WebSocket then gets 403 and editing fails.

- Set `PLATFORM_TRUSTED_PROXIES` to the address or network of the proxy (one node:
  `TRUSTED_PROXIES=` in `/opt/platform/.env`, see
  [infra/single/README.md](../../infra/single/README.md); cluster:
  `/etc/clusterforge/platform.env`). No `*`: the app refuses that at start.
- In NPM switch on **Websockets Support** for the Proxy Host.

The tunnel then takes the scheme from `X-Forwarded-Proto` and the user's IP from
`X-Forwarded-For`, with the same rules as the rest of the app, and passes them to DS.

## Before updating to 0.6.0

One check on the LXC, before the first run with office:

```bash
docker info --format '{{.Driver}} {{.MemoryLimit}} {{.CPUCfsQuota}}'
```

- The first word is `overlay2` (Docker's classic storage) or `overlayfs` (Docker 29 with
  containerd's storage): good.
- Another word (like `vfs`, `btrfs`, `zfs` or `fuse-overlayfs`): the script then leaves office off
  and says why; the platform works like 0.5.0. In Proxmox switch on **nesting** for this container,
  use a root disk on ZFS or ext4, and run the script again.
- Then `true true`: the kernel can set limits, and DS gets 2 GB of memory and 2 cores.
- If there is a `false` after the word: DS runs without that limit (the script leaves out
  `compose.office-limits.yaml`). That works; then check now and then with `docker stats` (see
  "Measuring the load").

The script also wants 8 GB free where Docker keeps its images (`df -h /var/lib/docker`). With less,
office stays off for that run and the script says so. You do the rest of the check after updating
("Checking the LXC").

## What the script does on every run with office

1. It reads `OFFICE` from the environment before `/opt/platform/.env` (only `aan` or `uit`).
2. Missing keys go into `.env` (`OFFICE=aan`, `OFFICE_JWT_SECRET`, `OFFICE_LINK_SECRET`), each on a
   line of its own, even if your editor saved the last line without a newline; an existing value
   always stays.
3. It checks Docker's storage driver (`overlay2` or `overlayfs`) and, if the DS image still has to
   be pulled, whether 8 GB is free.
4. The image: a pin in `.env` (`OFFICE_IMAGE`) wins. Otherwise the digest the script knows, first
   from Docker Hub, then from `mirror.gcr.io`; then it puts the Docker Hub tag
   (`onlyoffice/documentserver:10.0.0.1`) on it locally, on exactly that digest. Compose gets that
   tag. If nothing works: a running DS stays on its version, otherwise the platform starts without
   an editor.
5. It has the open documents saved in between (`app.cli office-checkpoint`).
6. It replaces the platform and waits until `/health` answers.
7. Only then does it update DS, and only if the image or the settings changed. If that fails,
   Docker's message is above it and the script says why at the end; the platform keeps working
   (without editor, or with last time's DS). Run the script again later.
8. Old DS images no container uses any more are removed, except the previous one (to roll back) and
   the pin.

## Updating DS

A new DS comes with a new platform version: the script knows the digest. Run the script; nothing
more is needed. The previous image stays.

While DS restarts, the PDF previews wait: a conversion that DS interrupted continues as soon as DS
is back, for up to 10 minutes, without anything failing. If DS is away longer, those documents show
on `/beheer` → Office as failed (code 2); **Retry failed** puts them back. If the platform stopped
in the middle of a conversion or an upload (out of memory, power loss), it cleans up the half files
itself at the next start (`/tank/platform/office/.tmp` and `/tank/platform/blobs/.tmp`).

After every start DS builds its fonts and then restarts docservice and the converter, 2 to 3
minutes after the start (on a busy machine up to ±12). A document open at that moment is lost
without DS saving it. That is why the platform says "Starting…" on `/beheer` during that time,
editing is not yet possible and conversions wait. It sees the end from the times of two DS files:
after the restart DS writes `api.js` again, later than `fonts_thumbnail.png` from the font build.
To look yourself:

```bash
dc exec office sh -c 'grep -E "stopped|success" /var/log/supervisor/supervisord.log | tail -6'
```

After `stopped: converter` and then `success: converter` the restart is over. If the platform still
does not see it after 15 minutes, editing is allowed anyway (with a warning in the app's log).

For platform developers: a new DS means a new tag and digest, and a new version, in these places,
in one commit:

- `OFFICE_TAG` and `OFFICE_DIGEST` in `infra/single/install.sh`;
- the default image (the tag) in `infra/single/compose.office.yaml`, and the pin example in
  `.env.example`;
- `OFFICE_TAG` and the digest in `e2e/office_ds.sh` (the `office` job in CI);
- the `entrypoint` in `infra/single/compose.office.yaml` and `e2e/office_ds.sh`: after removing the
  old pid file it calls `/app/ds/run-document-server.sh`, the entrypoint of 10.0.0.1. Check whether
  the new image still has it: `docker image inspect --format '{{json .Config.Entrypoint}}
  {{json .Config.Cmd}}' <image>` must give `["/app/ds/run-document-server.sh"] null`;
- the version that `command version` of the new image reports (for 10.0.0.1 that is `10.0.0.169`;
  `/beheer` → Office shows it): `PINNED_VERSION` in `api/app/office/monitor.py` and in
  `web/src/admin/format.ts`, and `PINNED` in `e2e/test_office_o5_real.py`. Forget one and `/beheer`
  reports "different version than pinned" (`office_version`) on every installation, or the
  `office` job fails;
- the fake DS follows the real one: `VERSION` and `BUILD_NUMBER` in
  `api/tests/fake_docserver/protocol.py` (the API tests compare those with `PINNED_VERSION`) and
  the version in `e2e/test_office_o5.py`. With a new DS also re-record the traces in
  `api/tests/fake_docserver/recorded/`.

That commit must pass the `office` job (the real DS, marker `office_real`; it starts DS with
compose's permissions and limits), and before a release also the install test
(`infra/single/tests/test_install_update.sh`, in the sandbox): only that one starts DS via
install.sh on the internal network. With a new version also check whether
`infra/single/office/local-production-linux.json` still matches the new image's `default.json`:
that file replaces whole lists (like `inputLimits`), so a type DS adds would otherwise fall outside
the limits. `e2e/test_office_o6_real.py` checks the limits.

## DS does not come up after a restart

The container runs, but `dc ps office` does not become `healthy` and `/beheer` → Office says after 2
minutes that DS is gone. Before 0.6.0 was finished this could happen after every restart of the same
container: a normal restart of the LXC or of Docker, `dc restart office`, a `docker kill`, out of
memory or a power loss. The cause was a stale supervisord pid file in the container. Since 0.6.0
the DS start (the `entrypoint` in `compose.office.yaml`) removes that file first, so this should no
longer happen. If you do see it (`dc logs office` shows "Starting supervisor: " without
"supervisord."), repair it like this:

```bash
dc exec office rm -f /var/run/supervisord.pid
dc restart office
```

or `dc up -d --force-recreate office` (everything of DS is in volumes). Then 2 to 3 minutes for the
fonts.

## Rolling back DS

Set the image you want to keep as a **pin** in `/opt/platform/.env`, by digest. First find that
image's tag, then ask for its names by digest:

```bash
docker images onlyoffice/documentserver
docker image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' onlyoffice/documentserver:<tag>
```

Take one of those lines (`…documentserver@sha256:…`) as the pin:

```bash
echo 'OFFICE_IMAGE=<that line>' >> /opt/platform/.env
```

and run the script. Do not use `<tag>@<digest>` yourself or the DIGEST column of `docker images`: if
the image came from `mirror.gcr.io`, Docker does not find such a name on the classic storage
(`overlay2`), and the script would want to pull it from Docker Hub. It uses the pin as it is, then
pulls no other image and never removes the pin. The previous image is still there after an update,
so going back works without internet. Back to the normal version: remove the `OFFICE_IMAGE=` line
from `.env` again and run the script.

Note: `/beheer` reports a DS older than 10.0 or a version other than the pinned one (message
`office_version`). An older DS may have other limits; so keep a pin short. Below 10.0 nobody can
edit (the editor says it is not set up correctly); previews and PDFs still work.

## Rolling back the app

**Preferably not the code, but office off:**

```bash
curl -fsSL …/install.sh | OFFICE=uit bash
```

The app then stays the new version and works as it did before office; DS is gone, its volumes stay.
On again with `OFFICE=aan`.

**If the code really has to go back** to a version without office (version 0.5.0 is commit
`3ccee0a`; there is no tag `v0.5.0`), the database must first go back to revision 0006, because an
older app does not start on a newer schema. Switch office off first with the current version, and
only then the app: that way DS stops while the app is still running, and whatever was still open
ends up in the files. (`dc stop platform` stops only the app, not DS. If DS only stops afterwards,
its last save finds no app any more; that work then stays in the DS volume, and after the schema is
rolled back the platform no longer knows it.)

1. First check that the old version is there, before you stop anything:
   ```bash
   git -C /opt/platform/src fetch -q origin
   git -C /opt/platform/src cat-file -e '3ccee0a^{commit}' && echo "goed: 3ccee0a is er"
   ```
   If this does not say "goed", stop here. With a version that does not exist, step 5 only fails
   after the app has stopped and the schema has been rolled back, and then the platform does not
   run until you run the script with a good version. For another old version put that commit in
   both commands.
2. Check `/beheer` → Office: no open documents any more (ask whoever is still editing to close), and
   **Unsaved** is empty (see below). That list comes from DS: so look while office is still on.
3. Switch office off, with the current version:
   ```bash
   curl -fsSL …/install.sh | OFFICE=uit bash
   ```
   The script first has everything saved in between and then stops DS, while the app still runs.
4. Stop the app and roll back the schema (the command asks for "ja"):
   ```bash
   dc stop platform
   dc run --rm --no-deps platform python -m app.cli db-downgrade 0006
   ```
5. Install the old version (office stays off), with the commit from step 1:
   ```bash
   curl -fsSL …/install.sh | PLATFORM_SRC_REF=3ccee0a OFFICE=uit bash
   ```
   Use the current script for this (via curl), not the old one: only the new one knows
   `PLATFORM_SRC_REF`, and it sees by itself that the old version has no office.

Afterwards the office sessions and the PDF state are gone (they were in the new columns and
tables). The PDFs in `/tank/platform/office/` may be deleted. The DS volumes stay until you remove
them yourself (below). The files, their versions, the accounts (2FA too) and the office secrets in
`.env` stay.

**Forward again:** run the script without `PLATFORM_SRC_REF`, with office on again:

```bash
curl -fsSL …/install.sh | OFFICE=aan bash
```

The app moves the schema back to the new revision itself at start. DS starts again on its volumes
and with the same secrets; after 2 to 3 minutes (the fonts) editing works again.

The install test (`infra/single/tests/test_install_update.sh`, steps R and V) walks through exactly
this.

## Unsaved work

If DS cannot hand a document back to the platform (the app was briefly away, for example during an
update or an LXC restart), DS keeps it as a "forgotten file" in the volume `platform_office-lib`.
The platform fetches such documents itself: at its start, as soon as DS is healthy again, and every
10 minutes. If the file has not changed in the meantime, the work goes into the file; otherwise as a
recovery copy for the owner.

What fails even then (quota full, document too large, owner gone) shows on `/beheer` → Office under
**Unsaved**, with the name and the owner. **Restore** makes the recovery copy after all (if there is
room now); **Delete** throws the work away. If the owner has permanently deleted the file in the
meantime (bin emptied), it says "the file no longer exists" and there is no Restore: the owner wanted
it gone, and the recovery cleans it up itself in its next round. A document the platform does not
know (another database) shows as "unknown". A document that does belong to the platform stays there
until it is saved or you delete it, even after 30 days: the platform only cleans up an old session
once DS no longer has the work.

Only remove the DS volumes when that list is empty:

```bash
docker volume rm platform_office-lib platform_office-data platform_office-logs platform_office-fonts
```

(only with office off; the next DS start is then a first start again).

## Measuring the load

On the LXC, while people are working:

```bash
docker stats --no-stream platform-office-1 platform-platform-1
uptime
free -m
```

and on `/beheer` → Office: the number of connections, people and documents, and the peak since the
app started. Every open editor tab is one connection.

- DS may use at most 2 GB of memory and 2 cores (if the kernel can set those limits;
  `docker info --format '{{.MemoryLimit}} {{.CPUCfsQuota}}'` then gives `true true`). If DS stays
  just under 2 GB, or sits at 200 % cpu for a long time, it is too much.
- The `max_editors` limit (default 20, on `/beheer` 1 to 500) applies per document: when that many
  people are already in one document, the next one cannot open it (`office_too_many`); the PDF
  preview still works. Set it lower if the measurement says so.
- After every DS start it is busy with fonts for 2 to 5 minutes. Measure afterwards.
- If DS was stopped by out of memory: `docker inspect --format '{{.State.OOMKilled}}'
  platform-office-1` then gives `true`. What was typed since the last intermediate save is lost: at
  most ±5.5 minutes (the app has it saved every 5 minutes, and checks for that every 30 s), plus the
  last ±2 s. A clean stop (`dc stop`, the script) saves everything.

## Checking the LXC

Once after the first installation with office, and after every change to the LXC:

1. **Docker:**
   ```bash
   docker info --format '{{.Driver}} {{.MemoryLimit}} {{.CPUCfsQuota}}'
   ```
   The driver is `overlay2` or `overlayfs`. If the limits are `false`, DS runs without a memory and
   cpu limit (the script then leaves out `compose.office-limits.yaml`).
2. **The image** is under the Docker Hub tag (that way every compose finds it), and that tag points
   to the script's digest:
   ```bash
   docker image inspect onlyoffice/documentserver:10.0.0.1 --format '{{.Id}} {{.RepoDigests}}'
   ```
   One of the names in `RepoDigests` ends in
   `@sha256:ca17889f10b11141cc6441836aebdd2835cf3e1b49681b2fd6e155c94b7850b3`.
3. **The internal network:** `docker network inspect platform_office --format '{{.Internal}}'`
   gives `true`, and `docker port platform-office-1` gives nothing.
4. **What listens on the LXC.** DS can reach the LXC itself through its network's gateway address;
   so nothing else may listen there except the platform's ports and SSH:
   ```bash
   ss -Hltn | awk '{print $4}' | sort -u
   ```
   Expected: `PORT` and `HTTPS_PORT` from `.env` (default 80 and 443) and, if you use SSH, 22. An
   address on `127.0.0.1` or `[::1]` (for example a mail server or DNS cache of the template) belongs
   to the LXC itself and is fine. Anything else on `0.0.0.0`, `*` or `[::]`: switch it off, or make
   sure it asks for its own login. SSH only with a key.
5. **DS starts:** `dc ps office` shows the container as `healthy` within a few minutes, and
   `/beheer` → Office says office works.
6. **Two people at once:** open the same Word file with two accounts, both type something, both
   close. The file's versions then have a new version with both texts.
