# Documentation

The internal notes about the platform, per subject. The work list is in
[../BACKLOG.md](../BACKLOG.md). The user and admin documentation of the docs site are the pages
with an `.nl.md` twin. The design notes per phase (phase 0 to 11) and the original plan are not
in this repository any more: they stay in the old development repository, which is now an
archive.

## Installing and updating

| Where | What |
|------|-----|
| [infra/single/README.md](../infra/single/README.md) | One Proxmox LXC, from the console (`install.sh`), updating and rolling back |
| [runbooks/cluster.md](runbooks/cluster.md) | Updating and rolling back the platform in the ClusterForge cluster |
| [runbooks/replicatie.md](runbooks/replicatie.md) | Copies per library in SeaweedFS |
| [runbooks/failover-test.md](runbooks/failover-test.md) | Failover test of the cluster |

## What the platform does (guides)

| Subject | Document |
|-----------|----------|
| **Getting started** (for family members: logging in, apps, photos, sharing, calendar) | [aan-de-slag.md](aan-de-slag.md) |
| **Admin guide** (accounts, login problems, storage, security, backup) | [beheer.md](beheer.md) |
| Indexing photos, thumbnails, direct loading | [fotos-indexeren.md](fotos-indexeren.md) |
| Live TV (IPTV) | [iptv.md](iptv.md) |
| Sport (replaces Endurain) | [sport.md](sport.md) |
| Automatic subtitles (Whisper) | [whisper.md](whisper.md), [infra/ondertitelaar](../infra/ondertitelaar/README.md) |
| Calendar and contacts (CalDAV/CardDAV) | [agenda-contacten.md](agenda-contacten.md) |
| Passkeys (logging in without password) | [passkeys.md](passkeys.md) |
| Client apps (Android, desktop, webOS) | [apps/](../apps/) |
| **The API for scripts** (logging in with a token, curl examples, WebDAV) | [api.md](api.md) |

## Runbooks (when something goes wrong)

| Component | Runbook |
|-----------|---------|
| Media and streaming | [runbooks/media.md](runbooks/media.md) |
| Office (OnlyOffice/Collabora) | [runbooks/office.md](runbooks/office.md) |
| Search and photos | [runbooks/zoeken.md](runbooks/zoeken.md) |
| Faces | [runbooks/gezichten.md](runbooks/gezichten.md) |
| The analysis container (faces, image search) | [runbooks/analyse.md](runbooks/analyse.md) |
| Updating and rolling back the cluster | [runbooks/cluster.md](runbooks/cluster.md) |
| Replication | [runbooks/replicatie.md](runbooks/replicatie.md) |
