# Disk usage (plugin `schijfgebruik`)

Shows what takes up the space, in the way QDirStat does: your own files in the cloud, and for
administrators the disks of the server and of other machines.

## What it does

**Disk usage** in the main menu (Files):

- **Map**: every block is as large as the folder or file it stands for, coloured by type. A folder
  shows what is in it as blocks inside its own block, as deep as they stay visible. Click a block
  to open that folder or file; the table below has the same numbers and sorts on name, size,
  number of files and date.
- **Largest files**, with filters on type, age, year or month, size class and name (`*` and `?`
  work), and moving several to the trash at once.
- **Largest folders**, counted by the files directly in them, and the **empty folders** (no file
  in them or below them), which can go to the trash one by one or all at once.
- **Types and clean-up**: usage per type, age, year and month of the last change, size class and
  format (each opens the matching files). Clean-up: removing older versions (keep the newest N,
  or only those older than N days), possible leftovers (empty files, `.DS_Store`, `Thumbs.db`,
  `~$` files, `.tmp`, `.bak`), empty folders, and links to the trash and the duplicates.
- **Server** (administrators), see below.

Your own files count with their logical size, like the storage quota. The Server tab shows the
blocks a file really takes on disk next to its length.

## The Server tab

Pick the system disk, the data folder, the NAS folder, an extra folder or a scan file. A folder is
read **once** into memory and kept for an hour after it was last looked at; everything else only
looks at what was read, so opening a folder, sorting and searching are immediate.

- **Folder**: the map, and a table with the space on disk, the share, the length, the number of
  files and folders, the last change, the owner and the permissions. Columns sort, and the folder
  is in the address, so back and reload work.
- **Files**: the largest, newest and oldest files, files with several hard links, sparse files and
  broken symbolic links.
- **Statistics**: per extension, per year and month of the last change, per size class, and counts
  of files, folders, links and special files.
- **Search** by name: contains, starts with, exact, or with `*` and `?`.
- **Disks**: the mounted disks with how full they are, and the scan files of other machines.

What it counts and how:

- A file with several hard links counts for an equal part per name, so the content is counted once.
- A folder that cannot be read is counted as such at any depth: the page says how many there are
  and lists them. They do not add to the size.
- Another disk mounted below the folder is named but not read, unless "also read other disks" is
  ticked. File systems that are no disk (`/proc`, `/sys` and the like) are never read.
- Reading runs in the background, one folder at a time, with progress and a stop button. It stops
  after the time set in the plugin (30 minutes by default); what was read so far stays and the page
  says that the numbers are not complete.
- A tree keeps at most 500 000 folders and files apart. Beyond that the smallest files are added
  up per folder; the totals stay exact and the page says from which size on.
- Reading a folder again refreshes that folder. The folders above keep their numbers until they
  are read again.

The tab only looks: nothing on these disks can be removed or changed from here. In a cluster it
shows the node the platform runs on. What was read lives in the memory of the platform: after a
restart, or when the platform moves to another node, a folder is read again when you open it.

### Disks the platform cannot see

The platform runs in a container and only sees what is mounted in it.

- **A folder of the host or a NAS**: mount it into the container (read-only is enough), and add its
  path inside the container under Admin → Plugins → Disk usage → *Extra folders on the Server
  tab*, for example `/host`.
- **Another machine**: download the script from the Disks tab and run it there. It needs Python 3.6
  or newer and nothing else, and only reads names and sizes:

  ```sh
  python3 hcx-diskscan.py /srv/data
  ```

  It writes one scan file (`hcx-scan-<host>-<date>.cache.gz`). Upload that file on the Disks tab;
  it then shows up in the list of roots and is looked at like a folder. `--cross` also reads other
  disks below the folder and `--exclude NAME` skips folders with that name. The file is in the
  cache format of QDirStat, so files written by QDirStat or `qdirstat-cache-writer` can be uploaded
  too, and the script's files open in QDirStat. At most 20 scan files of 256 MB are kept.

## Settings

Admin → Plugins → Disk usage:

| Setting | Meaning |
| --- | --- |
| Reading a disk stops after (minutes) | Default 30; 0 is no limit. |
| Folders that are not read | Names separated by commas, such as `.snapshot, @eaDir`; `*` and `?` work. With a slash the rule is compared with the whole path. |
| Extra folders on the Server tab | Paths inside the container, separated by commas. |

## How

- `app/schijfgebruik.py`: `tree()` adds up the sizes of your own files per folder from grouped
  queries.
- `app/schijfscan.py`: the Server tab. `Reader` walks a folder in a thread into a `Tree`; `Loader`
  builds the same tree from a scan file; `Jobs` runs one read at a time and keeps the trees.
- `app/schijflezer.py`: the script for another machine; served as it is by the API.
- `app/routers/schijfgebruik.py` and `app/routers/schijfscan.py`: the API under
  `/api/v1/schijfgebruik`. A path outside the chosen root, also through a symbolic link, gives 404.
- Web: `web/src/schijfgebruik`; `treemap.ts` has the layout (squarified treemap, nested).
- Scan files are kept in the plugin's own data folder (`<data>/schijfgebruik/scans`).
- No migration and no background task.
