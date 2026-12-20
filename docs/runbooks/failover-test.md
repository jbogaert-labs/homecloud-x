# Runbook: failover test (phase 1, milestone)

Goal from the step plan: hard-stopping node 1 loses 0 commits and 0 objects, and the service is
back within 2 minutes.

## Preparation

1. `https://app.<domain>/beheer` shows "All fine".
2. Find the current PostgreSQL primary (also on the admin page):
   `docker compose -f /opt/platform/compose.yaml exec postgres patronictl -c /etc/patroni/patroni.yml list`
3. Start a writer that writes a row and an object every second and logs the time
   (script follows in phase 1 part 2, `infra/scripts/failover-schrijver.py`).

## Test

1. In Proxmox, **hard-stop** the primary's container (Stop, not Shutdown). Note the time.
2. Measure:
   - promotion time: until the admin page shows a new primary (or `patronictl list` on another node)
   - VIP: `ping <vip>` and `curl -sk https://<vip>/` from another device
   - S3 writes: can the writer keep storing objects?
3. Check afterwards: the number of rows and objects equals what the writer logged as confirmed
   (0 lost).

## Recovery

1. Start the container again.
2. Patroni brings the old primary back as a standby (pg_rewind); check with `patronictl list`.
3. SeaweedFS: restore missing copies with
   `echo "lock; volume.fix.replication; unlock" | docker compose -f /opt/platform/compose.yaml exec -T seaweed-master weed shell`.
4. Record the measured times in this runbook.

## Results

| Date | Promotion time | VIP takeover | Lost commits | Lost objects | Note |
|------|----------------|--------------|--------------|--------------|------|
| | | | | | |

## What the app does during a short hiccup (bug fix round 8/12)

A new database connection retries when PostgreSQL briefly refuses (the VIP moving, a restart):
after 0.2 s, then doubling up to 2 s, at most 15 s in total, each attempt at most 5 s
(`app/db.py`, `CONNECT_RETRY_S`, `CONNECT_TIMEOUT_S`). A request then waits briefly instead of
failing. In the log: `Database niet bereikbaar (…); opnieuw proberen` and
`Database weer bereikbaar na … s`. If the database stays away longer, or a connection drops in the
middle of a request, the web app gets a 503 `db_unavailable` ("The database is briefly
unavailable. Try again in a moment.") instead of a bare 500.
