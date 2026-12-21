# Storage per file (plugin `blobinfo`)

Jonas 7-12: "show the separate blobs clearly and tell them apart, how big they are and how many
copies, in Files itself".

- Right-click a file or folder in Files → **Storage (blobs)…**.
- File: the current blob and that of every earlier version. Folder: the blobs of all files under
  it (each content once, the 200 largest), with how many files point to it.
- Per blob: its own colour from the hash (same content = same colour), the start of the SHA-256,
  the size, the number of copies and the folder on disk (`blobs`, `blobs-r1`..`r3`,
  `blobs-media`). An arrow (2× → 3×) = blob split moves it in the next round.
- At the top: together (logical), on disk (each content once) and with copies.
- The platform only knows the number of copies with `PLATFORM_BLOB_SPLIT=true`
  (docs/runbooks/replicatie.md): `blobs/` = `PLATFORM_BLOB_DEFAULT_COPIES`. Without split it says
  "unknown". A blob of a NAS folder (symlink) is 1× (on the NAS).
- References across the whole platform (ref_count) are only visible to an admin: otherwise it
  would reveal that someone else has the same content.

API: `GET /api/v1/blobinfo/{node_id}` (read permission needed). Code: `api/app/blobinfo.py`,
`api/app/routers/blobinfo.py`, `web/src/blobinfo/`. Off = no route and no menu item.

## Per library (bugfix round 1 of 8/12, point 4)

Jonas 8-12: "in Files show each separate library clearly with the size and how many copies".
Code: `api/app/libstorage.py` (core, shared by both places).

- **My files per library** (this plugin). First there was a total line at the top and a block per
  library with its folders (#381), with the normal list under it. Jonas 8-12 afterwards: "each
  library separately like at the bottom of my files but with the large number of files and so on,
  which I can expand and collapse and reorder library by library. lists must stay as they used to
  be, all below each other". Now:
  - no blocks at the top. Under the toolbar there is a **section** per library of your own and the
    section **Files** (your home folder without the root folders of your libraries): each the
    normal Files list (`web/src/Files.tsx`, FolderView with `section`), with everything that goes
    with it (open, select, right-click, drag, the viewer), under one header line with size,
    number of files and copies. A library shows the content of its root folder; Open opens that
    root folder as a normal page. View (list/grid), sorting and filter apply to all sections;
    selecting in one section clears the other, and the shortcuts work in the list that has focus;
  - each section collapses and expands (the arrow in the header line) and moves with the handle
    (drag) or with up and down. The server stores order and collapsed sections per user (table
    setting, `blobinfo_layout:<id>`, gone with the user), so the same on every device. A section
    is a library id or `outside` (Files);
  - at the bottom one line with the total: how much you store, how many files and what is still
    free (your quota minus what you use if the admin set a quota, at most what the storage has
    free);
  - `GET /api/v1/blobinfo/sections` (fast, without counting: your libraries with their root folder
    and your order; the list waits at most 1.5 s for it, so the root folders of your libraries do
    not show up in Files first), `GET /api/v1/blobinfo/libraries` (the numbers; counts with a
    5-minute cache, the lists do not wait for it) and `PUT /api/v1/blobinfo/layout {order,
    closed}`. The fields folders, more_folders and loose_files of /libraries are no longer used by
    the web app.
- **Everywhere in Files** (core, Jonas 8-12): sorting by name goes as a human reads, ignoring
  case and with numbers ("mfa codes" before "Nieuwe map", "foto 2" before "foto 10") once the
  whole folder is in; one click on the name column (name, icon or the space next to it) opens a
  folder or file, size and date select; the second click of a double-click no longer does
  anything in the folder that just opened (`web/src/browser/rowEvents.ts`).
- **/beheer → Storage** (core): the table **Files per library** with all libraries and their
  owner, and the row Outside the libraries. `GET /api/v1/admin/storage/libraries?fresh=`.
- Copies per library: on the NAS (NAS folder on) = 1, on the NAS; with `PLATFORM_BLOB_SPLIT` the
  own choice (Media → Libraries) or the cluster default; one server = 1; a cluster without split:
  "as the cluster's storage" (the platform does not know the number).
- Without the trash. The count (two queries per library over the tree) stays in memory for five
  minutes; Count again counts right away.
