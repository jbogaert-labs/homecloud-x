# FAQ

**I lost my password or my 2FA phone.**
On the sign-in page click *Forgot password or cannot sign in?*. You get a code; the admin runs
`docker exec -it $(docker ps -qf label=com.docker.compose.service=platform) python -m app.cli reset-account <code>`
and gives you a temporary password.

**Can I use it without a domain?**
Yes. In your own network it works on `http://<ip>`. For access from outside you need a domain
for HTTPS, or a reverse proxy.

**How do I change the language?**
Account menu (top right) → Language. The default for the installation is under
*Admin → Overview → Branding*.

**Does it work on a Raspberry Pi?**
Yes, the image exists for arm64 (a Pi 4/5 with a 64-bit OS and at least 4 GB). Office, faces
and media transcoding do need a stronger machine. *Translate (own engine)* also works on arm64, but
is slower there.

**Why is the update button missing?**
Either the installation is managed by ClusterForge (update there), the quick start is used
(`docker compose pull`), or the install script has not been run since self-update was added
(run it once more).

**Where are the logs?**
One-line install: `cd /opt/media && docker compose logs platform`. Full install:
`docker compose logs platform` in `/opt/platform/src/infra/single` (with
`--env-file /opt/platform/.env`), *Admin → Jobs* for background jobs, and *Admin → Crash reporter*
for errors of the server and the web app (with export to `.txt` or `.json`).

**How do I report a bug or a security problem?**
Bugs: *Admin → Crash reporter → Report a bug on GitHub* opens the issue template with the
version and installation filled in; *Report this crash on GitHub* also adds that crash as the log.
Check the log for personal data first. Security problems: privately, see
[SECURITY.md](https://github.com/jbogaert-labs/homecloud-x/blob/main/SECURITY.md).

**What is the licence?**
The [GNU Affero General Public License v3.0](https://github.com/jbogaert-labs/homecloud-x/blob/HEAD/LICENSE).
Use it, change it and share it freely; if you offer a changed version to others over a network,
offer them its source code too.
