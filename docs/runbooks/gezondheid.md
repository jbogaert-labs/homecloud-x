# Health and metrics (ClusterForge, Zabbix)

`/health` only says the process runs. For a real check there are two routes, both only with a
token:

| Route | Answer |
|-------|----------|
| `GET /health/details` | JSON with `status` (`ok`, `degraded`, `down`), version, node, mode and the state per component. **200** on ok and degraded, **503** on down. |
| `GET /metrics` | Prometheus text: `platform_up`, `platform_degraded`, `platform_database_up`, `platform_database_latency_seconds`, `platform_database_migration_current`, `platform_storage_writable`, `platform_storage_free_bytes`, `platform_storage_total_bytes`, `platform_media_worker_up`, `platform_users`, `platform_files`, `platform_blob_bytes`, `platform_info{version,node,mode}`, and the heavy tools: `platform_tools_running` (next to the limits `platform_tools_slots_total` and `platform_tools_slots_per_user`; e.g. an alert when running equals slots_total for a quarter of an hour), `platform_tools_runs_total{kind}` (pdf, convert, info, favicon, collage, animate, extract, pack, ocr), `platform_tools_seconds{kind}` (histogram of the duration; e.g. p95 with `histogram_quantile(0.95, rate(platform_tools_seconds_bucket[1h]))`), `platform_tools_refused_total`, `platform_tools_refused_by_kind_total{kind}` (429 "too busy") and `platform_tools_pdf_op_seconds{op}` (sum and count per PDF operation: average with `rate(..._sum[1h]) / rate(..._count[1h])`), `platform_tools_errors_total{kind,code}` (failed: the worker's error code, such as `pdf_unreadable`, or `crash` and `timeout`; a rising `crash` is worth an alert), and translation: `platform_tools_translate_total{kind}` and `platform_tools_translate_chars_total{kind}` (text or file) and `platform_tools_translate_errors_total{kind,code}` (e.g. `translate_unreachable`: LibreTranslate is gone), and `platform_tools_convert_total{format}` (converted images per target format). Counters since the start of the process, per node. |

## Turning it on

1. Put a long random token in `/opt/platform/.env`, for example the output of
   `openssl rand -hex 32`:
   ```
   HEALTH_TOKEN=<token>
   ```
2. Restart the app (`docker compose up -d` in `/opt/platform`, or via ClusterForge).
3. Test: `curl -H "Authorization: Bearer <token>" http://<node>/health/details`.

Without `HEALTH_TOKEN` the routes give 404, so nobody can probe what runs.

## What the components mean

- **database**: `SELECT 1` works (with the time), and the migration in the database is the one
  of the code (`revision` = `head`). An old migration (e.g. halfway through an update) is
  `degraded`; no database is `down`.
- **storage**: a file can be created and removed in the blob folder, and more than 5 % is free. A
  mount that hangs or is read-only is `down` (after 10 s); almost full is `degraded`.
- **media_worker**: the media worker answers within 3 s (`off` when media is off). Without worker
  Files works fine, so this makes the whole at most `degraded`.

## ClusterForge and Zabbix

- **ClusterForge check:** HTTP check on `/health/details` with the header `Authorization: Bearer
  <token>`; healthy = status 200. This way ClusterForge sees the difference between "port open"
  and "app works" (e.g. the SeaweedFS mount hangs: 503).
- **Zabbix:** an HTTP agent item on `/health/details` (JSON, preprocessing JSONPath `$.status`),
  with a trigger on `<> "ok"`. Or `/metrics` with Zabbix's Prometheus preprocessing (e.g.
  `platform_storage_free_bytes`).
