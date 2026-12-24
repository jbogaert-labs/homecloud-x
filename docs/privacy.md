# Privacy

**No telemetry.** The platform does not send usage statistics, crash reports or any other data
about you or your installation to the developers or to anyone else. There is no account with us,
no licence check and no "phone home". If an opt-in telemetry feature is ever added, it will be
off by default and announced in the changelog and on this page.

## Outgoing connections

The platform only connects to the internet for features you use. Each belongs to a plugin or
setting that you can turn off. A new installation without libraries only contacts GitHub, for the
client apps:

| Feature | Service |
|---|---|
| About & updates (release check) | GitHub API (`api.github.com`), when an admin opens the page |
| Client apps (Android, desktop and TV apps on the *Apps* page) | GitHub API and release downloads (`api.github.com`, `github.com`), at startup and every 6 hours |
| HTTPS certificates | Let's Encrypt |
| Film, series and music information | TMDB, MusicBrainz, Cover Art Archive, Open Library |
| Subtitles | OpenSubtitles (with your own key); Podnapisi and Addic7ed (through Gestdown) for films and series in a library, until you turn off the plugin *Extra subtitle sources* |
| Weather | Open-Meteo, RainViewer, MeteoAlarm |
| Maps and navigation | OpenStreetMap tiles/regions you download |
| Plugins with a download | the fixed download address of that plugin (checked with sha256) |
| External storage, sync, mail | only the servers you configure |

Faces, search by image, OCR and AI upscaling run **on your own server**; photos never leave it.
The browser of a user only talks to your platform (map tiles and fonts included), except embedded
content you add yourself (e.g. a YouTube video).

## Your data

Everything is stored in `DATA_ROOT` on your server. Logs mask tokens and share links. An admin can
see accounts and storage use, but not the content of encrypted face data.
