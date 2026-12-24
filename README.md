<p align="center">
  <img src="docs/assets/logo.svg" alt="HomeCloud-X" width="96">
</p>

<h1 align="center">HomeCloud-X</h1>

<p align="center">
  <b>A fast self-hosted cloud for your files, photos, films and music, with plugins for your home, studio and more.</b><br>
  English · <a href="README.nl.md">Nederlands</a>
</p>

<p align="center">
  <a href="https://github.com/jbogaert-labs/homecloud-x/releases"><img src="https://img.shields.io/github/v/release/jbogaert-labs/homecloud-x?include_prereleases" alt="Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/jbogaert-labs/homecloud-x" alt="License"></a>
  <!-- Activated after the security test round:
  <a href="https://scorecard.dev/viewer/?uri=github.com/jbogaert-labs/homecloud-x"><img src="https://api.scorecard.dev/projects/github.com/jbogaert-labs/homecloud-x/badge" alt="OpenSSF Scorecard"></a>
  <a href="https://github.com/jbogaert-labs/homecloud-x/actions/workflows/security.yml"><img src="https://github.com/jbogaert-labs/homecloud-x/actions/workflows/security.yml/badge.svg" alt="CodeQL and Trivy"></a>
  OpenSSF Best Practices: add its badge once the project is registered at bestpractices.dev
  -->
</p>

<p align="center">
  <a href="https://docs.jbogaert.be/homecloud-x/"><b>📖 Documentation</b></a> ·
  <a href="https://github.com/jbogaert-labs/homecloud-x/issues/new/choose">💬 Questions &amp; ideas</a> ·
  <a href="https://github.com/sponsors/Jonasz1996">💖 Sponsor</a> ·
  <a href="https://buymeacoffee.com/jbogaertlabs">☕ Buy me a coffee</a>
</p>

<p align="center">
  <img src="docs/assets/screenshots/dashboard.png" alt="HomeCloud-X dashboard" width="900">
</p>

<details>
<summary>More screenshots</summary>

| | |
|---|---|
| ![Files](docs/assets/screenshots/files.png) | ![Photos](docs/assets/screenshots/photos.png) |
| ![Films](docs/assets/screenshots/films.png) | ![Home](docs/assets/screenshots/home.png) |

</details>

> [!WARNING]
> **Early stage.** The core (files, photos, media) runs my own household every day. Many plugins are still **experimental**: they are marked as such in the app and may change or disappear. Keep a backup of your files and expect breaking changes before v1.0.

## Key features

- **Files** with sharing, versions, full-text search, WebDAV and the Nextcloud apps, and storage per library (built-in storage or a NAS folder).
- **Photos, films and music** with fast browsing, streaming and optional GPU upscaling.
- **Built for speed**: it was made to replace a slow Nextcloud setup, and performance stays the first priority.
- **Plugins** for *Home* (vehicles, plants, inventory, maintenance), *Studio*, weather, calendar and more, each one optional.
- **Notification center** for all your self-hosted apps (ntfy-compatible), with priorities 1-5.
- **Apps** for Android (phone, TV, Android Auto), desktop, webOS (LG) and Tizen (Samsung), plus an installable web app.
- **Virus scan** of uploads (ClamAV, optional) and local login with MFA, SSO (OIDC) as an optional extra.
- English and Dutch interface, built-in **About & updates**.

## Quick start

**Linux** (Debian, Ubuntu, Proxmox LXC, … with or without Docker installed):
```bash
curl -fsSL https://docs.jbogaert.be/homecloud-x/install.sh | bash
```
On a minimal Debian: `apt install curl` first; as root, leave out sudo.

**Windows** (PowerShell, Docker Desktop):
```powershell
irm https://docs.jbogaert.be/homecloud-x/install.ps1 | iex
```

The script checks your system, offers to install Docker, creates a `.env` with random secrets and starts HomeCloud-X.
Running the same command again updates it; your `.env` is never overwritten.
Then open the URL it prints and create the first admin account with the one-time setup code it shows.

## Requirements

| | Without optional parts | | With everything | |
|---|---|---|---|---|
| | **Minimum** | **Recommended** | **Minimum** | **Recommended** |
| CPU (amd64 or arm64) | 2 cores | 4 cores | 2 cores | 4 cores |
| RAM | 1 GB | 4 GB | 4 GB | 8 GB |
| Disk | 10 GB + your files | 20 GB + your files | 30 GB + your files | 50 GB + your files |
| Software | Docker 24+ with Compose v2 | | | |
| GPU | not needed | | | optional, for upscaling and transcoding |

*Without optional parts* is what the one-line install starts (files, photos, calendar, media with direct play, the stable plugins).
Download and IPTV plugins and experimental plugins start switched off: turn them on in *Admin → Plugins*.
*With everything* adds office, the media worker (transcoding) and faces / search by image.
Measured on fresh installs; details in [Installation](https://docs.jbogaert.be/homecloud-x/install/).

## Other ways to install

- **Docker Compose by hand**: download [`deploy/compose.yaml`](deploy/compose.yaml), set `JWT_SECRET` to a random value in a `.env` next to it, `docker compose up -d`. See [Installation](https://docs.jbogaert.be/homecloud-x/install/).
- **High availability with ClusterForge**: install the platform as an app on a 3-node ClusterForge cluster (database failover, shared VIP, backups before every update). See [ClusterForge](https://github.com/jbogaert-labs/clusterforge).

## Documentation

[Installation](https://docs.jbogaert.be/homecloud-x/install/) ·
[Configuration](https://docs.jbogaert.be/homecloud-x/configuration/) ·
[Backup](https://docs.jbogaert.be/homecloud-x/backup/) ·
[Updating](https://docs.jbogaert.be/homecloud-x/updating/) ·
[Security](https://docs.jbogaert.be/homecloud-x/security/) ·
[FAQ](https://docs.jbogaert.be/homecloud-x/faq/)

## Security

Found a vulnerability? Please **do not** open a public issue. Report it privately as described in [SECURITY.md](SECURITY.md).

## Support the project

HomeCloud-X is free. If it helps you, you can [💖 sponsor me on GitHub](https://github.com/sponsors/Jonasz1996) or [☕ buy me a coffee](https://buymeacoffee.com/jbogaertlabs). It keeps the updates coming.

## About this project

Built by a sysadmin as a homelab hobby, developed with the help of AI (Claude) and tested daily on a multi-node Proxmox cluster.
The code is largely "vibe-coded" with Claude: I design, test and run it, the AI writes most of the code. Review it like you would any young project before trusting it with important data.

## License

[GNU AGPL-3.0](LICENSE). You may use, change and share it; if you offer a modified version as a service, you must share your changes too.
