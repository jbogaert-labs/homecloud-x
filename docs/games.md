# Games (plugin `games`)

State: 7-12-2026, feature "New library Games" from the maintainer's planning of 6/12. Built in and on by
default. No migration, no container, no background job.

## Use

1. Media → New library (or right-click a folder) → kind **Games**. Every folder (or every single
   file) directly in that folder is a game; a `cover.jpg` / `folder.png` / `poster.webp` in a
   game's folder becomes its cover.
2. **Copies in the cluster**: /beheer → Media → Libraries → copies (1, 2 or 3). That is the same
   per-library replication as for movies and series (`app/blobsplit.py`): the content moves to
   `blobs-r<n>/`, a folder of its own with its own replication rule in SeaweedFS
   (`docs/runbooks/replicatie.md`, only with `PLATFORM_BLOB_SPLIT=true`).
3. **Downloading**: Media → Torrents → kind **Games** (Prowlarr categories 1000 Console and 4000
   PC, The Pirate Bay 401-408 and 499) → target: the Games library. After downloading, the game
   is a folder in the library.
4. Tab **Games** at the top (after Music): per library the games with cover, size and number of
   files; search by name; a click opens the folder in Files.

## How

- A Games library is a `MediaLibrary` with `kind = "games"` (no new table): sharing, permissions,
  copies and Torrents work as for media. `NO_SCAN` in `app/media/types.py`: the scanner prepares
  nothing for this kind, no media items are created.
- `GET /api/v1/games` (`app/routers/games.py`, `app/games.py`): per visible Games library the
  games, with size and files in one recursive query per library (max 2000).
- On /media the card of a Games library opens the page /games.
- Off: no route, no tab, no kind Games in New library (409 `media_games_off`) or Torrents.
  Existing Games libraries and their files stay.
