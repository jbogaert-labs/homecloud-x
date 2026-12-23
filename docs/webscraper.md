# Web scraper (plugin `webscraper`)

As of 7-12-2026. Goal: replace Harvester with "a web scraper". Which Harvester exactly was not clear;
this is a general web scraper that does what such apps do (jobs with addresses, items and fields,
next pages, detail pages, schedule, export, feed, webhook). If Harvester has an export of its jobs,
an import can be added.

As of 8-12-2026 the request was "a combination" of Instant Data Scraper / Web Data Harvester (fast,
no setup, lists and tables) and WebScraper.io (own rules, sitemaps, pagination). Part 1 is **Quick
scrape**, part 2 the **rules mode** with sitemaps like WebScraper.io (both below). No migration: a
sitemap is a job of kind `sitemap`.

## Quick scrape (like Instant Data Scraper)

- **Quick scrape** button at the top of the web scraper (`/webscraper/snel`). An address →
  **Detect**: the server looks for the lists and tables on the page, the best first, and shows the
  rows of the best one. **List or table** / **Try another table** picks another (at most 10, with a
  preview of the first row). **Own selector for the rows**: CSS or XPath, the columns are found
  along with it.
- **Columns**: texts, links (`href`) and images (`src`) in the rows, aligned by their path inside
  the row, with a name from a table header or the element's class. The name can be changed in the
  table header; the cross removes a column (it can be restored). The screen shows the first 200
  rows, the export contains everything.
- **Next pages**: the server suggests the link to the next page (`rel=next`, "Next", "›", a
  pagination with the next number, …), or you pick none or your own selector (**Test**). **Follow
  next pages**: your browser requests page after page with the same columns, with a random wait
  between min and max seconds, at most so many pages (up to 1000) and 50,000 rows; skip duplicate
  rows (stops when a page brings nothing new), stopping is always possible, and a page already done
  stops it too.
- **Export**: CSV (semicolon and BOM, for Excel; a cell starting with `=`, `+`, `-` or `@` that is
  not a number gets a `'` in front so Excel does not turn it into a formula), **Excel** (`.xlsx`,
  made by the server, without formulas), JSON, or **Copy** (tab-separated, to paste into a
  spreadsheet). Nothing is stored.
- **Save as job**: a normal job with the same items, fields (the first link is the key) and next
  page (at most 50), daily, with a notification on new items; the first run starts right away.
- **Page with a login or JavaScript**: the **bookmarklet** (drag the button to the bookmarks bar).
  On the page you want to scrape it sends the HTML as your browser shows it now to Quick scrape
  (window `webscraper-snel`): it says "hello" (`postMessage`, only to this platform's address) until
  Quick scrape has loaded and answers, then sends the page. With rows on screen Quick scrape asks
  whether the new page should be **added to the rows** (same columns; that way you go page by page
  by hand) or detected again. What you are doing is kept in that tab (`sessionStorage`), even when
  the bookmarklet reloads the window. Some sites do not allow a window to another site
  (`Cross-Origin-Opener-Policy`); then a **saved page** helps: Ctrl+S and open the file (the address
  for the links comes from the address field, the canonical link or `og:url`).
- Headers (a Cookie) can be sent along with the fetch, but are not stored (with Save as job they
  are, encrypted, as with every job).

How detection works (`app/scraper_instant.py`, standard library only):

- Candidates: children of one parent with the same tag and (almost) the same classes, table rows
  with cells, and repeating groups deeper in the tree; menus, headers, footers and the like do not
  count. A score from the number of rows, how much text, links and images they hold and how alike
  the rows are.
- Per table a selector that picks (almost) exactly those rows, preferably with classes so it works on
  the next pages too; classes that differ per row (`card-1`, CSS-in-JS hashes, `active`) do not
  count. Table rows get `:has(> td)` (the header row drops out).
- The selectors (`app/scraper_css.py`) work like jQuery: all CSS combinators and attribute
  comparisons, `:not()`, `:is()`, `:has()`, `:nth-child()` and the like, plus jQuery's
  `:contains()`, `:eq()`, `:first`, `:last`, `:gt()`, `:lt()`, `:even`, `:odd`, `:header` and
  `_parent_` (the element itself), and XPath. The same engine now also runs the jobs.
- A page of 2000 cards (0.7 MB) is detected in about half a second.
- JSON: the lists of objects (`data.results`, …), the fields of the first object and the address of
  the next page (`next`, `links.next`, `paging.next`, …).

## Rules mode: sitemaps like WebScraper.io

For a job choose the kind **Sitemap (own rules, like WebScraper.io)**. A sitemap is a tree of
selectors, with the same kinds and the same JSON format as the WebScraper.io extension (`_id`,
`startUrl`, `selectors` with `id`, `type`, `parentSelectors`, `selector`, `multiple`, ...). Paste an
export from WebScraper.io (Sitemap → Export Sitemap) into the setup or take it over with **Import
setup**; every job (also a normal one, converted) can be downloaded again as a sitemap under
**Share** (`GET /jobs/{id}/sitemap.json`) for Import Sitemap in the extension.

- **Start addresses**: up to 500, with ranges like WebScraper.io: `[1-10]`, `[001-100]` (leading
  zeros when start and end are equally long), `[0-100:10]` (steps). At most 5000 after expanding.
- **Selectors**: element (a block; the selectors below search inside it), text (with regex: what
  matches), link (`id` and `id-href`), image (`id-src`), attribute, HTML, group (everything together
  as JSON), table (columns header → name; the preview suggests them from the header row),
  pagination, links from sitemap.xml (also an index, or via robots.txt; filter by regex and
  priority). Clicking, scrolling and popup links are impossible without a browser: they work as a
  normal element on what is already there (a popup follows the address in href, data-href or
  onclick).
- **Records like WebScraper.io**: whatever is not "multiple" goes with every record; every selector
  with "multiple" makes its own records (two lists side by side are not paired per row). A link with
  selectors below it opens the page behind it: the records come from there, completed with what the
  link and the selectors above it already had. A link to a file (pdf, zip, ...) is not a page: then
  the link itself is the record.
- **Pagination**: a pagination finds the other pages (and itself: its children work right away on
  the first page, with what was above) and keeps searching on every page, with or without itself as
  parent. The old recipe (a link with itself as parent) works too.
- Every page once per run (by address, without #), in the order they are found; at most 1000 pages
  per run (configurable, default 100) and 5000 records. The key: the selectors marked "key",
  otherwise the href of the first link (not the pagination).
- **Editor** (`web/src/scraper/Sitemap.tsx`): the tree (each selector under its first parent, with
  "also under"), a form per kind, paste and export, and the **preview**: what the sitemap finds on
  one page (records, count per selector, the pages that come next). For a found page, View shows
  that page with the selector that opened it, like browsing in WebScraper.io. Converting a normal
  job (items → element, fields, next page → pagination, detail page → link with children) happens
  when choosing the kind.
- Code: `app/scraper_sitemap.py` (validation, WebScraper.io's DataExtractor rebuilt, the crawler,
  sitemap.xml, conversion), `app/scraper.py` (`crawl_sitemap`), API `POST /sitemap/preview`,
  `POST /sitemap/convert`, `GET /jobs/{id}/sitemap.json`; tests
  `api/tests/test_webscraper_sitemap.py`, `e2e/test_webscraper_sitemap_web.py`.

## What it does

- **Web scraper** in the main menu (group More): the jobs on the left (a blue dot = new items you
  have not seen yet), the chosen job on the right with the tabs Results, Setup, History and Share.
  Buttons: Fetch now, Pause, Copy, Delete.
- **Setup** of a job:
  - Addresses (at most 20). `{page}` in an address goes through page 1, 2, 3, … until nothing new
    comes in (or the maximum number of pages).
  - Kind: a web page (HTML) or JSON (an API).
  - **Items**: where each item is. HTML: a CSS selector (`li.product`, `table tr`) or XPath
    (`//div[@class='card']`), the same selectors as Websites uses. JSON: a dotted path
    (`data.results`, `*` = every element). Empty: the whole page is one item.
  - **Fields** per item: a name, a selector inside the item (empty = the item itself) or a JSON
    path, and what to take: the text, the HTML, a link (`href`, as a full address), an image (`src`,
    also `data-src` and `srcset` from lazy loading) or another attribute. A **regex** takes a part
    (the first group, or what matches). **Key**: which fields say it is the same item (e.g. the
    link); without a key all fields together. **All**: every found value (a list) instead of the
    first.
  - **Next page**: a selector to the link (or a JSON path to the address), at most 50 pages per
    address.
  - **Detail pages**: follow the link in a field and take more fields there, for new and changed
    items (at most 50 per run; the rest next run).
  - Schedule (manual only, or every quarter of an hour up to weekly), notification (none, on new, on
    new and changed items), how many items to keep (100 to 20,000).
  - More settings: GET or POST with a body (`{page}` becomes the page number), headers (Cookie,
    Authorization; stored encrypted), wait between pages, webhook.
  - **Preview** fetches the first page and shows the first 20 items. Without CSS knowledge you get
    **suggestions**: the elements that repeat on the page (with their count) and for the first item
    a title, link, image and price (for a table row the columns, with the names from the header).
    "Quick start": all links, or table rows.
- **Results**: a table with the fields; filter on everything, currently on the page, new since your
  last visit, changed (the previous value as a tooltip) or gone; search; load more. Export to CSV
  (semicolon, for Excel), Excel (`.xlsx`) or JSON; clear results.
- **History**: the last 50 runs with duration, status (succeeded, partly succeeded, failed, nothing
  found), pages, found, new, changed, gone and the error.
- **Share**: a feed (RSS 2.0 and JSON Feed 1.1) with a secret key in the address, for an RSS reader
  or Home Assistant; new key or switch off. Exporting and importing the setup (a JSON file with all
  jobs, without headers) is at the top of the page.
- After a run: a notification (kind `scrape`, link to the results; also via ntfy and mail when those
  plugins are on), but not on the first run (then everything is new). The webhook gets a POST with
  `{job, new, changed}` (also the first time: another system wants everything).

## How

- `app/scraper_extract.py`: standard library only, on top of `app/websites_text.py` (HTML tree, CSS
  and XPath selectors). Fields, regex (with a check for a repetition inside a repetition like
  `(a+)+`, which can search forever), JSON paths, the key (sha256) and the suggestions.
- `app/scraper.py`: a run first fetches all pages (without an open database transaction), then
  stores in one go (new, changed with the previous data in `prev`, still there), fetches the detail
  pages and sends notification and webhook. A lock (`running_at`, an UPDATE with the old value in
  the WHERE) makes sure a job never runs twice at once, not in the cluster either or with the
  button. A lock older than 30 minutes belongs to a node that stopped; while a run is going it
  refreshes its lock every 5 minutes (a sitemap of 1000 pages takes longer).
- Task `app.scraper:loop` checks every 30 s which jobs are due (at most 10 per round, 2 at once).
  Fetching goes through `app.websites.fetch_page` (5 MB per page, only text, HTML, JSON and XML,
  redirects followed).
- Gone = not seen in the last run that fully succeeded. A run that finds nothing (status "nothing
  found") or only partly succeeds makes nothing gone.
- Tables `scrape_job`, `scrape_item`, `scrape_run` (**migration 0054**). Removed with the user or
  the job (CASCADE). Off or removed: the tables and data stay.
- Plugin option `alleen_internet`: no addresses in the own network (also not after a redirect, and
  not for the webhook either).

## API

See the docstring of `app/routers/webscraper.py`: jobs (CRUD, copy, fetch now with `?wait=true` to
wait), items with filters, runs, export (CSV, Excel, JSON), feed (without login, with `?key=`),
preview, export or import setup, and for Quick scrape `POST /instant` (detect, or with `columns` a
next page with the same columns; with `html` the server fetches nothing) and `POST /xlsx` (rows from
the browser as an Excel file). For the rules mode `POST /sitemap/preview` (one page with a sitemap,
under a parent), `POST /sitemap/convert` (a normal job as a sitemap) and
`GET /jobs/{id}/sitemap.json`; a WebScraper.io sitemap is also accepted by `POST /definitions`.

## Deliberately not

- No browser on the server: pages that only show their content with JavaScript stay empty for a
  job. Quick scrape handles them through the bookmarklet (your own browser). Many of those sites
  also have a JSON API (see the browser's network tab): then use kind JSON. The Browser plugin
  (Chromium) is an interactive browser without a scraping link.
- No own browser extension (would need developer mode or our own Web Store account); the
  bookmarklet works in every browser. Instant Data Scraper's "infinite scroll" is therefore not
  possible: scroll yourself and then click the bookmarklet.
- No login with a form; headers yes (a Cookie from your browser, or a token).
- Sitemaps: no clicking, scrolling or waiting for JavaScript (`delay` and `clickType` are kept for
  the export, but not used); the table selector does not take over the columns by itself (the
  preview suggests them).
- No robots.txt and no proxies: the platform fetches with a normal browser User-Agent and the wait
  you set.
