# Following websites (plugin `websites`)

As of 7-12-2026. Request from Jonas: replace changedetection.io. Fetch websites every so often,
keep the versions, show and track the differences, and preferably work with the Chrome extension
of changedetection.io (or an own extension that can do more later).

## What it does

- **Websites** in the main menu (group More): a list with labels; per website the differences
  between two versions (by default the last two), all versions with their text, Check now, Pause,
  Edit and Delete. A blue dot = a change you have not seen yet.
- Per website: address, name (empty = title of the page), label, how often (5 minutes to 1 week,
  hourly by default), a **filter** (CSS selector such as `#prijs` or `div.product > span`, or
  XPath such as `//div[@id='prijs']`), lines you want to **ignore** (e.g. a date or counter) and
  whether you want a **notification**. With **Preview** you immediately see which text the server
  keeps.
- **Price and stock of a product** instead of the text: the server reads what the shop itself
  publishes (schema.org as JSON-LD or microdata, or the Open Graph tags). A filter goes before
  that. The list and the history show the price of every version.
- **Only notify me when**: words appear or disappear, an amount drops to or rises to a value, or a
  product is back in stock. One of them is enough. Every change is still kept as a version.
- **Own headers** (for example a cookie), stored encrypted.
- **Open in a browser** for pages that need JavaScript, with steps (click, type, wait, scroll) and a
  picture of the page. This needs the page browser, see below.
- **Import**: a backup of changedetection.io (`.zip`, or the older `url-watches.json`) or a text file
  with one address per line. Labels, filters, ignored lines, trigger words, headers, intervals and
  browser steps come along; the old versions do not. A website with a filter we do not know (such as
  `jq:`) is added without it, and paused.
- On a change: a notification (kind `website`, with a link to the differences). When the plugins
  `ntfy` or `mail` are on, it goes there too (hook `notification_added`).

## How

- `app/websites.py`: fetching (httpx, at most 5 MB, redirects followed, only text, HTML, JSON and
  XML), comparing on the sha256 of the text, storing the snapshot, notification. The task
  `app.websites:loop` checks every 20 s which websites are due (at most 20 per round, 4 at a
  time). In the cluster the task runs on every node; a website is claimed first (UPDATE of
  `next_check_at` with the old value in the WHERE), so one node fetches.
- `app/websites_text.py`: standard library only. HTML becomes text (script, style, svg and head
  drop out; a new line after each block element). JSON is indented with sorted keys. Differences
  with `difflib`, with 3 lines of context.
- Tables `web_watch` and `web_snapshot` (**migration 0046**). At most 100 versions per website.
  Gone with the user or the website (CASCADE). Off or removed: the tables and data stay.
- Plugin option **Internet addresses only** (off by default): then the server fetches nothing
  from the own network (not even after a redirect).
- `app/websites_product.py`: price and stock. The version keeps them as text without a language
  (`12.99 EUR`, `InStock`) and as `facts`. Pages are read in a process of their own (`app/apart.py`).
- `wants` in `app/websites.py` decides on the notification, `app/websites_import.py` reads the
  backup.
- **Migration 0075**: `web_watch` gets `kind`, `browser`, `private` (headers and steps, encrypted),
  `rules` and `facts`; `web_snapshot` gets `facts` and `shot` (JPEG, only the last 10 per website).
- Whether a website is up is not checked here on purpose: this plugin follows content.

## The page browser

Without it, the server sees a page that builds its content only with JavaScript as empty. Such a
site often has a JSON address you can follow instead. When that is not possible, run
[`infra/page-browser`](https://github.com/jbogaert-labs/media/tree/main/infra/page-browser): one
container with Chromium (amd64 and arm64), on the machine of the platform or on another one. Fill in
its address and token at Admin → Plugins → Website changes.

- `app/websites_browser.py` asks `POST /render` with the address, headers and steps, and gets the
  HTML and a picture back. Every page gets a new browser in a process with a time limit.
- The same rule for the own network as without a browser: Chromium only reaches the network through
  a proxy in that process, which refuses addresses in the own network unless an administrator turned
  off **Internet addresses only**.

## The Chrome extension

Chosen: **compatible with the existing extension** of changedetection.io (Chrome Web Store,
`kefcfmgmlhmankjmnbijimhofdjekbop`, source code Apache-2.0 on GitHub). Why: it works right away,
gets updates from the Web Store, and an own extension needs either developer mode (no automatic
updates, warning at every start) or an own Web Store account. What the extension does is small
and fixed, so rebuilding it is little work. An own extension is still possible later, on the
same API (e.g. with "show the differences of this page").

What the extension expects (read in its source code, version 0.3.2):

| Step | Extension | Platform |
|---|---|---|
| Linking | on a tab ending in `#api` it reads `document.getElementById("api-key").textContent`; base = address without `/settings` | page `/websites/settings#api` with `<code id="api-key">`; base becomes `https://<host>/websites` |
| Testing | `GET <base>/api/v1/systeminfo` with `x-api-key` | `{version, watch_count, processors: [text_json_diff, restock_diff]}` |
| Labels | `GET <base>/api/v1/tags` | `{uuid: {uuid, title}}` (fixed uuid per label) |
| Adding | `POST <base>/api/v1/watch` `{url, tag?, processor?, include_filters?}` | 201 `{uuid}`; `include_filters[0]` becomes the filter |
| Opening | `<base>/edit/<uuid>` | page `/websites/edit/<id>` |

The extension calls from `chrome-extension://…` without cookies: the routes under
`/websites/api/v1/` give CORS (`Access-Control-Allow-Origin: *`, preflight 204) and only know the
**API key** (per user, stored encrypted in setting `websites_keys`, looked up by sha256). The key
only gives access to your own followed websites. A new key invalidates the old one immediately.
`restock_diff` becomes price and stock;
other processors give 400.

## API

See the header of `api/app/routers/websites.py`.
