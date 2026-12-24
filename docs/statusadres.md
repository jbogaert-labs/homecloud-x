# Status address in the LAN

Plugin `statusadres` (built in, off on a new installation; 8-12, for the "API keys and usage" tile of
his homepage). A small address **without login and without key**, only from the own network,
that returns a cached copy of what the platform itself gets from OpenSubtitles
(`/api/v1/infos/user`). Code: `api/app/routers/statusadres.py`, tests:
`api/tests/test_statusadres.py`.

## Address

```
GET http://<address of the platform in the LAN>/api/v1/status/opensubtitles
```

Port 80 (plain http in the LAN). In the cluster the address is the VIP of the platform (the same
as `PLATFORM_LAN_ADDRESS`), so it keeps working after a failover; with the single install the IP
of the container.

```json
{
  "opensubtitles": {
    "status": "ok",
    "remaining_downloads": 15,
    "allowed_downloads": 20,
    "downloads_count": 5,
    "reset_time_utc": "2026-12-09T00:00:00Z",
    "checked_at": "2026-12-08T14:05:12Z"
  }
}
```

| `status` | Meaning |
| --- | --- |
| `ok` | As OpenSubtitles says it now. |
| `stale` | The request to OpenSubtitles failed just now; the last good counters with their `checked_at`, and `error`. |
| `not_configured` | No OpenSubtitles key in Admin → Media → Subtitles. All counters `null`. |
| `no_account` | A key without account: OpenSubtitles then gives no counters. All counters `null`. |
| `error` | Not yet succeeded since start or since a different key. `error`: `refused` (key or account refused), `limited` (too many requests) or `failed` (unreachable, bad answer). |

- **Never** the key, user name, password, user_id or the level of the account; nor the text of an
  error.
- **Cached**: at most one request to OpenSubtitles per 15 minutes, one at a time (whoever asks
  meanwhile gets the same answer). The login token lasts 12 hours; a refused token = log in again
  once. A different key or account in Admin counts immediately. A homepage that asks once an hour
  thus costs one request per hour at OpenSubtitles.
- **reset_time_utc**: `/infos/user` does not say it. OpenSubtitles resets the counter at midnight
  UTC (their message on a full counter: "Your quota will be renewed in … (… 23:59:59 UTC)"), so
  the next midnight UTC after `checked_at` (01:00 in Brussels in winter).
- `Cache-Control: no-store`; no CORS: the homepage fetches it server-side.

## LAN only

The address of the requester **and** every address in `X-Forwarded-For`, `X-Real-IP` and
`Forwarded` must be in the LAN: 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, loopback, link-local
or fc00::/7. Otherwise `403 lan_only`. Whoever comes from outside via Nginx Proxy Manager (your
own domain) is thus refused, even when `PLATFORM_TRUSTED_PROXIES` is empty (then NPM itself looks
like the requester, but NPM puts the real address in `X-Forwarded-For` and `X-Real-IP`).

## Turning it off

Admin → Plugins → **Status address in the LAN** off: the route then no longer exists (404).
