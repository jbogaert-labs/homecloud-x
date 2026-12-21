# Music per folder and profiles (plugin `muziekmappen`)

Request from Jonas (6-12): "Music: settings per subfolder and an image per folder; view profiles
and download playlists in one go." Plugin `muziekmappen` (feature, on by default). No migration,
no task; off = no routes, no tabs, no JS (own chunk).

## Folders (Music → Folders)

- The subfolders of a music library as they are on disk, as tiles with an image, and the tracks
  in the open folder (`?map=`; empty = the root). Play, add to the queue, and **Download**: the
  whole folder as zip (the existing Files download, `POST /api/v1/archive/link`).
- Image per folder: the chosen image, otherwise a file `cover`, `folder`, `front`, `album` or
  `albumart` (.jpg/.jpeg/.png/.webp) in that folder. Shown via the normal previews.
- **Settings** (whoever may edit the library): own name, image (from the folder) and order (file
  name, track number, newest first). Applies to everyone who sees the library. Setting
  `music_folders` = `{map_id: {title, image_id, sort}}`.
- Choosing an image (Jonas 7-12): **From Files** (a copy in the folder, without storing the
  content again) or **From your PC** (upload to the folder). The file is named `cover.<ext>`
  (taken: `cover (1).<ext>`) and is chosen right away.

## Albums per folder (Jonas 7-12)

"Albums must be based on folders": with the plugin on, every folder with tracks is one album in
Music → Albums (`app/media/music.py`, key `f|<map>`), whatever the tags say. A folder
`CD1`/`Disc 2` counts as the folder above it. Name: the one from Settings, otherwise the folder
name (without year: `Gold (1992)` → `Gold`, year 1992). Cover: the chosen image, otherwise
cover.jpg etc. Artist: the album artist tag if present, otherwise the most common artist. Loose
tracks in the root of the library: albums by tags. Plugin off: albums by tags. Saving in
Settings queues a new grouping.

## Profiles (Music → Profiles)

- On an own playlist: **On my profile** (on/off) and **Download** (zip).
- Music → Profiles: who put lists on their profile; per profile the lists and **Download all**
  (all tracks of all lists in one zip). You only see and download tracks you may read yourself
  (the same rule as for playlists). Not for guests.
- Setting `music_public` = `{user_id: [playlist_id, ...]}` (at most 200 per person).

## API

```
GET /api/v1/muziekmappen/libraries/{id}/folders/{map|root}           → FolderView
PUT /api/v1/muziekmappen/libraries/{id}/folders/{map}/settings       → FolderSettings
GET /api/v1/muziekmappen/public                                      → [playlist_id]
PUT /api/v1/muziekmappen/public/{playlist_id}  {public}              → [playlist_id]
GET /api/v1/muziekmappen/profiles                                    → [ProfileCard]
GET /api/v1/muziekmappen/profiles/{user_id}                          → Profile
GET /api/v1/muziekmappen/profiles/{user_id}/playlists/{playlist_id}  → PlaylistDetail
```
