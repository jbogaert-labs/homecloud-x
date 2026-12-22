# Bookmarks (plugin `bladwijzers`)

Keeps links in folders and with tags, with a readable copy of every page. Replaces Linkwarden.

## What it does

- **Bookmarks** in the main menu (Tools, under Web). Paste a link and save it; the server fetches
  the page and fills in the title. *With details* also asks for a folder, tags and a note.
- Folders (nested, with a colour), tags, pinning, sorting, and searching in titles, addresses,
  notes, tags and the saved text. Several links at once can be moved, tagged, refreshed or deleted.
- **Saved copy**: the readable text of the page (headings, paragraphs, lists, quotes, code). It
  stays when the page disappears. Nothing of the page itself (scripts, styles, images) is kept.
- **Broken links**: the server visits every link again after a number of days and lists the ones
  that no longer work.
- **Sharing**: a folder with other users (read only or *can edit*, including the folders below it),
  or with a public link that shows the links of that one folder without logging in. A public link
  never shows the saved copies or the folders below it.
- **Import** from a browser (bookmarks file) or Linkwarden (JSON export); **export** as a bookmarks
  file every browser can read. Links you already have are skipped.
- A **button for the bookmarks bar** opens the form with the current page filled in. It passes the
  page in the URL fragment, which browsers never send to a server.

## Options (Admin → Plugins → Bookmarks)

| Option | Default | Meaning |
|---|---|---|
| `controle_dagen` | 30 | how often a link is checked again, in days (0 = never) |
| `alleen_internet` | on | only fetch pages on the internet, never addresses in the local network |

With `alleen_internet` off, local addresses are fetched only for links that were saved by an
administrator (`bookmark.added_by`), also in shared folders.

## How

- `app/bladwijzers.py`: visiting pages, the readable copy, access to folders, import and export.
  The task `app.bladwijzers:loop` claims a bookmark with an UPDATE first, so in a cluster only one
  node fetches it.
- `app/routers/bladwijzers.py`: the API under `/api/v1/bladwijzers` (listed at the top of the file).
- Tables `bookmark_folder`, `bookmark_member` and `bookmark` (**migration 0073**).
- A change is sent as the live event `bladwijzers` to the owner and everyone who shares a folder.
- Web: `web/src/bladwijzers`, pages `/bladwijzers`, `/bladwijzers/<id>` (the saved copy) and
  `/b/<token>` (public). The token is masked in logs.

## Limits

- Pages that only show their content with JavaScript give an empty copy: no browser runs.
- No screenshots or PDF copies of pages.
