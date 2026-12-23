# Nextcloud plugins: research and advice

As of 1-12-2026, thread "Build the plugin system". Question: can the platform use
plugins (apps) of well-known software such as Nextcloud, if that is not too much work? Guideline
9: only via an adapter layer, never in the core. Speed stays priority 1 (Nextcloud never became
really fast).

Research only: nothing was built for this.

## Short answer

**Running Nextcloud apps themselves: no.** That is not an adapter but a second Nextcloud.
**Feasible and small: per popular app, rebuild the protocol the phone and desktop apps use**, as
a plugin of its own. That way the well-known clients (Notes, Bookmarks/floccus, …) work with the
platform, without PHP and without slowing the core. For files, calendar and contacts that is
already done (WebDAV, login flow v2, CalDAV, CardDAV).

## The three ways, with the work

| Way | What it is | Work | Advice |
|---|---|---|---|
| **A. Run Nextcloud apps (PHP)** | Load Nextcloud's app folder: PHP runtime, the whole OCP API (hundreds of interfaces: database, files, users, events, …), their Vue frontend in our web app | months, and then keeping up with every Nextcloud version | **no**: that is rebuilding Nextcloud itself, with its slowness |
| **B. "ExApps" via AppAPI** | Nextcloud's newer external apps (Docker containers that talk to Nextcloud over HTTP) | weeks: the AppAPI plus the OCS routes they call back; there are few, mostly AI apps | **no**: a lot of work for few apps the maintainer needs |
| **C. Protocol adapters per app** | Rebuild the REST API of one app, so the existing clients talk to it; the data lives in our own model or simply in Files | 1 to 5 days per app | **yes, per app**, as a plugin |

## Candidates for way C

| App | What the clients use | Where the data would live | Work | Remark |
|---|---|---|---|---|
| **Notes** | REST `/index.php/apps/notes/api/v1/notes` (Android app "Nextcloud Notes", iOS, desktop QOwnNotes) | simply as `.md` files in the folder **Notes** in Files, as Nextcloud does it itself | ±1 day | the smallest and most useful; search, versions and sharing then work by themselves |
| **Bookmarks** | REST `/apps/bookmarks/public/rest/v2` (browser extension floccus, Android app) | own table | ±2 days | floccus can also just sync a file via WebDAV: that works already |
| **Deck** (kanban) | REST `/apps/deck/api/v1.0` | own tables | ±4-5 days | bigger: boards, cards, labels, assigning |
| **News** (RSS) | REST `/apps/news/api/v1-3` | own tables + fetching in the background | ±1 week | needs a background task (task queue) |
| **Tasks** | CalDAV VTODO | exists already | 0 | the calendar already does tasks |
| **Contacts / Calendar** | CardDAV / CalDAV | exists already | 0 | |
| **Talk, Mail, Photos, Memories** | own APIs | n/a | n/a | the platform has its own media and photos; do not rebuild |

Each adapter is a plugin in the catalogue (`docs/plugins.md`) with `category="integratie"`. Its
routes are under `/index.php/apps/<app>/…` and `/apps/<app>/…`, with the same login the Nextcloud
clients already use (app passwords, `app/nc/`). Off = those routes do not exist. The core knows
nothing about it.

## Advice

1. No general "install Nextcloud apps": too much work and it makes the platform slower.
2. **Notes** as the first adapter plugin (±1 day). The notes are ordinary files in the folder
   Notes, so nothing can get lost and the Nextcloud Notes app works right away.
3. After that only an adapter when the maintainer really uses a client (Bookmarks, Deck or News). The maintainer
   decides that per app.

Plugins of other well-known software are even less suitable. Jellyfin and Plex plugins are .NET
or Python code for their own server, and Home Assistant integrations belong to Home Assistant.
There too: at most rebuild a client's protocol, never run their code.
