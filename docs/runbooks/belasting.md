# Runbook: load test (uploads and listings)

Open item of phase 2 of the original plan: "Load test: 50 parallel uploads, 200 req/s on
listing". Own script, no k6: `e2e/perf/belasting.py` (only the Python standard library, runs from
any PC with python3).

## What it does

1. Creates a folder `belasting-<date>-<time>` in your home folder.
2. **Uploads**: 50 connections at once, each one file of 5 MiB with its own random content (the
   server cannot deduplicate). Measures p50, p95, max and MiB/s.
3. **Listings**: 200 requests per second on the content of that folder
   (`/files/{map}/children`), spread over 20 connections, for 30 seconds. Measures p50, p95, p99,
   max and how often the rhythm was not met ("times behind").
4. Puts the folder in the trash and deletes it for good (`--niet-opruimen` keeps it).

Output: a block `=== kort ===`. With `--json uit.json` everything as JSON.

## Running against the test LXC

Use the test LXC (192.168.1.113), not the cluster: the test writes 250 MiB and asks for 6,000
listings.

```sh
python3 e2e/perf/belasting.py --url http://192.168.1.113 \
  --email you@example.com --wachtwoord '…'
```

When 2FA is on for your account (mandatory by default), logging in with only a password gives no
token. Then take the token from the browser: open DevTools (F12), tab Network, click a request to
`/api/v1/…`, copy the header `Authorization` without `Bearer ` and pass `--token '<token>'`. The
token is valid for 15 minutes, a run takes about a minute.

Via HTTPS with a self-made certificate: add `--onveilig`.

## Rate limits

The server has rate limits per user. They stay on in a real installation; if you see
`fouten {'429': …}` in the output, you are measuring the limit and not the server. Then lower
`--lijst-rps`, or run on a test installation with `PLATFORM_RATE_LIMITS=false`.

## Gates

Without options it is only a report. With `--poort-upload-p95 <ms>`, `--poort-lijst-p95 <ms>` and
`--min-rps <n>` the script exits with 1 when a gate is not met, and also on any error (5xx, 429,
connection lost).

## In the tests

`api/tests/test_belasting.py` (marker `belasting`, not in the normal run) starts an empty server
and runs the script small (10 × 1 MiB, 50 per second, 5 s):

```sh
cd api && uv run pytest -m belasting tests/test_belasting.py -s
BELASTING_ARGS="--uploads 50 --lijst-rps 200 --duur 30" uv run pytest -m belasting tests/test_belasting.py -s
```

With `BELASTING_DATABASE_URL=postgresql+asyncpg://…` the server runs on that empty PostgreSQL
database instead of SQLite (like the cluster).

## First measurement and what it shows (sandbox, 30-11-2026)

4 cores, SQLite, one app process, folder of 50 files:

| | result |
|---|---|
| 50 uploads of 5 MiB at once | 50/50 in 2.7 s (93 MiB/s), p95 2.6 s |
| listings, 1 client sequentially | ±115 per second, p50 8 ms |
| listings, 4 clients | ±80 per second, p50 49 ms |
| listings, 20 clients (goal 200/s) | ±35 per second, p50 566 ms |

One process on SQLite does not reach the gate of 200 per second. A profile (cProfile on
`python -m app.serve`) shows where the time goes: not in the Python code of the route, but in the
back and forth to the aiosqlite thread. A listing does 8 SQL queries (user, login, folder,
children, count, tags, shares twice), and each query goes 4 to 5 times to that thread and back
(execute, fetch, close): ±40 times per request. With more clients at once the pool threads and
the event loop fight over the GIL, and throughput drops instead of rising.

Possible improvements, not built yet: fewer queries per listing (the two share queries and the
count combined), and a second app process (uvicorn `--workers`; that requires the background
tasks to run in only one process). On PostgreSQL (asyncpg, no thread) this matters less.

## Second measurement: SQLite versus PostgreSQL (sandbox, 30-11-2026)

Same machine, folder of 5 files, 20 clients, goal 200 per second, 10 s:

| | listings per second | p50 | p95 |
|---|---|---|---|
| SQLite (aiosqlite) | 72 | 276 ms | 378 ms |
| PostgreSQL 16 (asyncpg) | 133 | 139 ms | 233 ms |

On PostgreSQL the app process runs at ±90 % of one core during the test: it computes, it does not
wait. That is ±7 ms of Python per listing, spread over HTTP, the four middlewares, the token,
SQLAlchemy's SQL construction and the response; there is no single place that costs most of it.
httptools and uvloop are already on. A smaller pool for SQLite (1 or 2 connections instead of 15)
gave ±100 per second, but then everything (also a search of 120 ms or a task) waits for that one
connection; that was not built.

Conclusion: 200 per second needs a second app process (or a second node behind the VIP), not a
faster route. That is a design choice: the background tasks, the live updates (SSE, now in the
process's memory) and the limits must then work across processes. For an installation with a
handful of users 130 listings per second on PostgreSQL is plenty; the gate of 200 stays a goal
and not a requirement until the maintainer decides otherwise.
