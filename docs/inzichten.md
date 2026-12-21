# Insights

As of 1-12-2026, thread "Build the Insights dashboard as a plugin". Request from Jonas: "insights
monitoring like powerbi". Plugin `inzichten` (built in, on by default), following
`docs/plugins.md`. Own code: no Grafana, Metabase or chart library.

## Components

| Part | Where | What |
|---|---|---|
| Sources | `api/app/insights/sources.py` | fixed list: System, Files, Watching, Downloads, Torrents, Tasks, Security, Activity, Sport. Per source measures (count, size, hours, km, …) and groupings (kind, user, node, …). No free SQL. |
| Queries | `api/app/insights/query.py` | a tile = one SELECT: period (`hours`), grouping or time (minute/hour/day/week/month, "auto" on the period), second grouping as series (max 6), filters, compare with the previous period. 60 s cache per user and query, 20 s time limit. |
| Dashboards | `api/app/insights/dashboards.py` | grid of 12 columns; tiles `kpi`, `line`, `area`, `bar`, `hbar`, `donut`, `table`. Default dashboards in code (`std-…`, read only, copying possible); own ones in `insight_dashboard`. |
| Meter | `api/app/insights/meter.py` | the plugin's task: every minute per node CPU, load, memory, disk, app memory, streams; for the platform (one node, `singleton.once`) database and queue, every hour also accounts, files and storage. Summarised per hour; minutes kept 49 h, hours 400 days. |
| API | `api/app/routers/insights.py` | `/api/v1/insights/…`: sources, query, queries (all tiles in one request), dashboards (CRUD). |

## Web app

| Part | Where | What |
|---|---|---|
| Page | `web/src/insights/InsightsPage.tsx` | `/inzichten/:id?`, for an admin `/beheer/inzichten/:id?` (tab Insights in Admin, Jonas 8-12; `/inzichten` sends an admin there, with the query; no longer in the main menu): on the left the dashboards (default, own, shared), on the right the grid. At the top period, user (admin) and the cross filter: click a bar, row or pie slice and every tile with that grouping filters on it. Refreshes every minute while the page is visible. All tiles in one request (`/queries`). |
| Charts | `web/src/insights/charts.tsx` | own SVG/HTML: number with difference, line, area, bars (stacked per series), horizontal bars, donut (max 7 + rest), table. Hover with values, legend from two series, a table for screen readers. Colour follows the series name (8 fixed colours, light and dark). |
| Editing | `web/src/insights/TileEditor.tsx` | add or change a tile (source, measure, grouping or time with series, chart, period); move, wider/narrower, taller/shorter, remove. Default or shared dashboard: "Make a copy". |
| Menu | `web/src/App.tsx` | "Insights" in the bar, only when the plugin is on (`usePlugins`). The page is an own chunk (`budget.mjs`: `src/insights/` belongs to the plugin modules). |

## Monitoring (thresholds)

`api/app/insights/alerts.py`: rules on the System measurements (measurement,
average/highest/lowest, over N minutes, above or below a threshold). The meter checks them every
minute per node, in its singleton part. Newly exceeded: a notification (`notify` kind `insight`)
for every admin; back to normal: another one. Not again every minute. Rules in setting
`inzichten:regels` (without a row the default rules: memory > 95 %, CPU > 95 % over 30 min, queue
> 500, failed tasks > 20; disk > 90 % is off by default, because `notify.disk` already exists),
what is exceeded in `inzichten:alarm`. No migration. `GET/PUT /api/v1/insights/alerts` (admin); in
the web app the button **Thresholds** and a bar "Exceeded" above the dashboard.

Every tile has a button **Download as CSV** (made in the browser, semicolons, in Dutch with
decimal comma, so Excel opens it right away).

## Own files (CSV and Excel)

`api/app/insights/datasets.py`: a CSV (also `;` and decimal comma, utf-8 or Windows-1252), TSV or
xlsx (first sheet) from Files is a source `file:<node-id>`. The first row holds the column names;
per column we determine the kind: numbers give the measures "Sum of …" and "Average of …" (plus
always "Number of rows"), the first date column is the time (per day, week, month; period from
now), text columns are groupings and filters. Limits: 25 MB, 100,000 rows, 50 columns. Computed in
Python, not in the database; the read file stays in a small cache per content (16 files), so a
changed file is read again automatically.

- `GET /api/v1/insights/file-sources/{node_id}`: the source (measures, groupings, whether there
  are dates).
- `POST /api/v1/insights/dashboards/from-file {"node_id"}`: a new own dashboard with tiles (count,
  sum, average, per month, per first text column, top table).
- Files: right-click a .csv, .tsv or .xlsx → **Analyse in Insights** (only when the plugin is on).
- Whoever may not see the file (no owner, no share) gets 404, also in a shared dashboard.

## Extension 7-12 (Jonas: storage, per user, shares)

- Files: also average size, users with files, and grouping per size class.
- New sources: **Trash** (count, size), **Old versions** (count, size), **Sharing** (shared,
  public links, people, shared items; per kind, permission, user, password, expiry date),
  **Users** (admin: accounts, storage in use, files, quota, shared, media libraries per account;
  per role, state, quota) and **Media libraries** (items per library and kind).
- Dashboard Storage: trash, old versions, shared, public links, files per size. New default
  dashboard **Users** (admin): storage, files, quota, sharing, trash per user and media per
  library.
- All without migration: ordinary counts on existing tables, only when a dashboard is open.

## Permissions

- An ordinary user only sees their own rows (files, trash, old versions, sharing, media
  libraries, watching, torrents, activity, sport). System, Tasks, Downloads, Security and Users
  are admin only.
- A dashboard belongs to whoever makes it. Only the admin can share one (then everyone sees it,
  read only). A tile a user may not see cannot be saved by them either.

## Costs (guidelines 1, 5, 7)

- Off: no import, no routes, no meter, no JS (`tests/test_plugins_kosten.py`).
- On: one task, a few small queries per minute (insert of ±10 points, a count of the queue); the
  big counts once per hour. Nothing in the path of a request.
- Queries only when someone has a dashboard open, with cache.

## Later

- More sheets than the first, and joining columns across two files (like a relationship in Power
  BI): not built yet.
