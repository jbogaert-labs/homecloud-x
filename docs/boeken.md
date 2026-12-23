# Books (plugin `boeken`, replaces Readarr)

As of 7-12-2026, requested as "Readarr plus the option to download and to set the number of
copies". Built in and on by default, needs nothing (without qBittorrent and Prowlarr everything
works except automatic downloading). Migration 0056 (`book_author`, `book`, `book_grab`),
background task `app.boeken.engine:loop` (every minute, on one node in the cluster).

13-12-2026: next to decommission is Readarr, so everything Readarr still had and Books did not is
listed below under **Everything from Readarr** (no migration: all in `setting` rows and in the
`ids` of authors and books).

## Use

1. **Create a library.** Media → New library (or right-click a folder) → kind **Books**. The folder
   has the same shape as with Readarr: `Author/Title (Year)/files`; `Author/Series/01 - Title`,
   loose files (`Author - Title.epub`) and audiobooks with CD folders are recognised too. Every 10
   minutes (or with **Scan**) the folder is read: new files become authors and books (source "on
   disk", not monitored), known books get their files. `Title.epub` and `Title.mobi` are one book.
2. **Copies in the cluster.** Books → Settings → Libraries (or /beheer → Media → Libraries): 1, 2 or
   3 per library, the same per-library replication as films and Games (`app/blobsplit.py`, only with
   `PLATFORM_BLOB_SPLIT=true`). When creating via the API, `copies` can be passed right away.
3. **Add.** Books → Add → search an author or a book at Open Library (name, title or ISBN). An
   author: monitor (all books, only new, none), format (e-book, audiobook or both) and search right
   away. Which books of an author are added is governed by the profile (Settings → Which books).
4. **Automatic download.** A monitored book of a monitored author that misses a format and has
   already been released is searched once every 12 hours (Search now moves it to the front): at
   Prowlarr in Torznab 7000 (books) or 3030 (audiobooks) and at the search sources of plugins (The
   Pirate Bay 601/602 and 102). The choice follows the settings: languages (the first wins), formats
   (in order), minimum seeders, size, title and no collections. The best goes to qBittorrent; after
   downloading the files land in `Author/Title (Year)/` in the library (e-books optionally renamed
   to "Title - Author"), the torrent is removed (no seeding). Failed or stuck for 6 hours: removed,
   put on the book's blocklist, and another one is tried right away.
5. **Pick yourself.** On a book's page: *Pick a release yourself* shows all releases with why they
   do (not) fit; *Download anyway* works too. Activity shows what is running (progress, speed,
   seeders, Stop) and the history (Forget).
6. **Download to your device.** On a book's page each file separately or everything as a zip;
   *Open folder* goes to Files. Also for someone the library is shared with (read only; adding,
   searching and settings are for an administrator).
7. **Import from Readarr.** Books → More → Import from Readarr: address and API key (not stored).
   Imports authors and books (monitored, series, language, ISBN, cover, description, format from
   the quality profile) and where the files were. Then copy Readarr's folder to the library folder;
   the scan links the files. Importing again creates no duplicates; a second Readarr (audiobooks)
   turns the same books into "E-book and audiobook". Readarr can then be switched off.

Otherwise like Readarr: Wanted (what is missing), Calendar (what came out in the last month and
what is coming), per author Refresh (new books from Open Library), Search missing, (un)monitor all
books, rename; per book edit (title, other titles, series, year, date, language, ISBN) and pick an
Open Library edition (cover, ISBN, language, the title as an other title: that way search also
finds the Dutch edition).

## Everything from Readarr (13-12)

- **Settings** are a page of their own (Books → Settings, `/boeken/instellingen/<section>`):
  - *Quality*: languages, formats in order, **upgrade until** per kind (cutoff) with "search for a
    better format" (upgrades: the worse file goes to the bin after import), largest e-book and
    audiobook (MB), minimum seeders.
  - *Which books* (metadata profile): minimum editions and pages, skip without year or ISBN, skip
    collections and in-between parts (1.5), unknown language yes/no, skip titles with certain words.
  - *Releases* (release profile): must contain, must not contain, preferred (one per line,
    `/regex/` allowed); **RSS** (every quarter of an hour the newest books and audiobooks at
    Prowlarr, compared with everything missing or upgradable); prefer usenet.
  - *Naming*: templates for an author folder, a book folder and the file name (`{Schrijver}`,
    `{Titel}`, `{Jaar}`, `{Reeks}`, `{Deel}`, `{Taal}`, `{ISBN}`, also in English) with a preview,
    and **Organise whole library** (first a preview, then move and rename; empty folders go to the
    bin).
  - *Usenet*: SABnzbd (API key) or NZBGet (user and password), category and the folder at the
    downloader; key and password are stored encrypted and never returned. Prowlarr then also
    searches the Newznab indexers; the platform reads finished downloads from
    `<data>/import/usenet` (share that folder with the downloader).
  - *Lists* (Import lists): a Goodreads shelf (RSS address), an Open Library reading log
    (`user/want-to-read`) or list, or a CSV export from Goodreads or The StoryGraph. Updated every
    12 hours; new books are added (monitor, format and search right away per list).
  - *Exclusions*: authors and books that do not come back; Restore is here.
  - *Status* (Health): qBittorrent, usenet, Prowlarr, RSS, Open Library, lists and the folders, with
    the latest result; **RSS now**.
  - *Libraries*: copies in the cluster.
- **Remove** (author or book, also a selection): *also the files* (to the bin) and *exclude* (does
  not come back on refresh or through a list; adding it yourself lifts the exclusion).
- **Add** monitors like Readarr: all, only new, missing, existing, first, latest or none; and
  separately "monitor new books".
- **Select** (Mass Editor) for Authors and Books: monitor, unmonitor, format, search, refresh,
  (un)monitor new books, organise and remove in one go.
- **Merge** (on a book or author page): another book or author is absorbed (titles, files,
  downloads, the folder; e.g. "on disk" + Open Library).
- **Organise files** per book, author, selection or library.
- **Series** (Library → Series) with complete/incomplete, books as **covers**, extra filters (not
  monitored, upgradable, with e-book, with audiobook, in a series, language).
- **Wanted → Better format** (cutoff unmet) with *Upgrade all*.
- **Calendar → In your own calendar**: an iCal link with a secret key per user (a new link
  invalidates the old one; `&ongevolgd=1` also includes unmonitored books).
- **Import from Readarr** also imports the settings (metadata, quality and release profile, naming)
  and the edition titles as other titles; **Compare** counts authors, books, monitored books, books
  with files and files in Readarr and here, with the first 50 that are missing. Changes nothing: the
  step before switching Readarr off.

## Reading, listening and My books (13-12, part 2)

- **Read** (book page → *Read* or *Continue reading*, `/boeken/lezen/<book>?bestand=<id>`): an EPUB
  in the browser, with the table of contents, previous/next chapter (also with the arrow keys), font
  size, light/sepia/dark, serif or sans serif and full screen. Your position goes to the server, so
  you continue on another device. At the end: *Read*. A PDF opens in the Files viewer (*Open*);
  other formats (MOBI, AZW3) you download or send to your e-reader.
- **Listen**: an audiobook plays in the music player, all parts in order (natural sort: part 2
  before part 10), continuing where you were (Media's per-file progress) and at your own speed
  (0.75× to 2×, only for spoken word).
- **My books** (tab, per user): want to read, reading, read, stopped; stars, started/finished on,
  how far, a note; *Read per year* (books and pages). *Import from Goodreads or StoryGraph*: the CSV
  export; status, stars, dates and reviews carry over for books already in a library (by ISBN,
  otherwise title and author).
- **To e-reader**: mails the e-book (EPUB, otherwise PDF, at most 50 MB) via your own account in the
  Mail plugin to your e-reader's address (My books → *On your e-reader*; for Kindle first add your
  own address as an approved sender).
- **OPDS catalogue** (`/api/v1/boeken/opds`) for KOReader, Moon+ Reader, Thorium, …: log in with
  your e-mail address and an **app password** (Account → Apps and sync), never your normal password.
  Libraries, New, All, Authors, My books per status and search (OpenSearch); only books with an
  e-book, only what you may see.
- **Notification** (notification centre) when a monitored author gets a new book on refresh (from
  this or last year, or without a year), for the library owner, whoever added the author and whoever
  has a book by that author in My books.

## How

- A Books library is a `MediaLibrary` with `kind = "books"` (`NO_SCAN`: the media scanner ignores
  it). Sharing, permissions, copies and Torrents work as for media; Media → Torrents knows the kinds
  Book and Audiobook.
- `app/boeken/library.py` reads the folder (one recursive query) and links folders and files to
  books; `openlibrary.py` (search, works, editions, authors; own User-Agent without personal data),
  `covers.py` (covers as webp in the data folder, signed addresses), `formats.py` (judging
  releases), `engine.py` (the round), `readarr.py` (import), `settings.py` (setting `boeken`). API:
  `app/routers/boeken.py` under `/api/v1/boeken`.
- 13-12: `manage.py` (remove, exclude, merge, select, organise), `lists.py` (setting
  `boeken_lijsten`), `usenet.py` (setting `boeken_usenet`), `naming.py` (templates); the round's
  status is in setting `boeken_status` (so every node sees the same), the iCal keys in
  `boeken_kalender` (sha256 + encrypted). Exclusions: an author's `ids["skip"]` and `skip_authors`
  in the lists; merged folders: `ids["paths"]`. Extra API: `app/routers/boeken_meer.py`. A usenet
  download has a guid starting with `nzb:`.
- Part 2: table `book_read` (migration 0065; status, stars, dates, how far, note and the position in
  an EPUB per user and book; merging takes the rows along), `reading.py` (rules, per year, CSV from
  Goodreads/StoryGraph), API `app/routers/boeken_lezen.py` (My books, position, import, listen,
  e-reader) and `app/routers/boeken_opds.py` (OPDS 1.2, own XML; Basic with an app password). The
  notification: kind `book` in `notify.py`, created in `engine.announce`. Listening uses Media's
  progress (`PUT /api/v1/media/progress`) with the media profile; the music player reports only for
  spoken word (`spoken` in the row).
- The reader: `web/src/boeken/epub.ts` (zip, package, table of contents, rewriting CSS, percentage)
  and `epubDom.ts` (each chapter rebuilt without scripts, forms, frames or outside addresses; links
  through the reader). The book sits in an iframe with `sandbox="allow-same-origin"` (no scripts);
  the app's CSP still applies, so the CSS comes as a constructed stylesheet (adoptedStyleSheets) and
  a style attribute via element.style. The CSP does not load fonts from the book (@font-face): the
  book gets the chosen font.
- Web: `web/src/boeken/` (BoekenPage, Lists, Detail, Activity, Dialogs, Settings, Manage, Mine,
  Reader), dictionary `boeken.nl/en.ts`, error codes `i18n/errors/boeken.ts`.
- Tests: `api/tests/test_boeken.py`, `test_boeken_bibliotheek.py`, `test_boeken_meer.py` (with fake
  Open Library, Prowlarr, qBittorrent, SABnzbd, Goodreads and Readarr) and `test_boeken_lezen.py`,
  `web/src/boeken/model.test.ts`, `epub.test.ts`, `reader.test.ts`, `e2e/test_boeken_web.py`.

## Not tested against the real thing

Open Library, Prowlarr, qBittorrent, Readarr, SABnzbd, NZBGet and Goodreads were not reachable from
the build environment; the tests use fake services that mimic their API. First real use: check in
Activity whether a download is queued, in Settings → Status whether RSS works (Prowlarr returns the
newest releases for an empty query), and use **Compare** after importing.

## Off

No route, no menu item, no kind Books in New library (409 `media_books_off`) or Torrents, no round.
Existing libraries, their files and the lists stay; switch it on again and everything is back.
