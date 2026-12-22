# Disk usage (plugin `schijfgebruik`)

Shows what takes up the space. Replaces QDirStat.

## What it does

**Disk usage** in the main menu (Files):

- **Map**: every block is as large as the folder or file it stands for, coloured by type. Click a
  folder to look inside; the table below has the same numbers.
- **Largest files**, with filters on type and age, and moving several to the trash at once.
- **Largest folders**, counted by the files directly in them.
- **Types and clean-up**: usage per type, format and age (each opens the matching files), removing
  older versions (keep the newest N, or only those older than N days), and links to the trash and
  the duplicates.
- **Server** (administrators): the disk of the node you are connected to. Choose the system disk,
  the data folder or the NAS folder. Read only.

Your own files count with their logical size, like the storage quota. The Server tab shows the
blocks a file really takes on disk; hard links count once and other mounted disks are skipped.

## How

- `app/schijfgebruik.py`: `tree()` adds up the sizes per folder from grouped queries; `Scan` reads
  a folder on disk in a thread. One scan at a time, and it stops after 25 seconds; the page then
  says that the numbers are incomplete.
- `app/routers/schijfgebruik.py`: the API under `/api/v1/schijfgebruik`. A path outside the chosen
  root, also through a symbolic link, gives 404.
- Web: `web/src/schijfgebruik`; `treemap.ts` has the layout (squarified treemap).
- No migration and no background task.
