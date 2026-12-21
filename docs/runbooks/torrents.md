# Runbook: the Torrents page and the torrent sites

The page **Media → Torrents** (`/media/torrents`) searches all torrent sites of Prowlarr at once,
gives a chosen release to qBittorrent and then imports it into a library by itself. You manage the
torrent sites themselves at **/beheer → Movie/series download → Torrent sites (Prowlarr)**, via
Prowlarr's API; Prowlarr's own page on port 9696 is no longer needed. The code is in
`api/app/arr/torrents.py` and `api/app/arr/indexers.py`.

## Who may do what

| Who | What |
| --- | --- |
| Admin | search freely, choose a release, stop downloads, refuse requests, manage torrent sites |
| Family member | make a request in their own words, see their own requests and their downloads, withdraw a waiting request |
| Guest | nothing (403) |

A request gets live notifications: started, done or refused. The admins get a notification on
every new request.

## Beforehand

1. Prowlarr and qBittorrent are linked at /beheer → Movie/series download (address and API key of
   Prowlarr, address and login of qBittorrent). Without those two the page says "Set up Prowlarr
   and qBittorrent first" (error `arr_torrents_off`).
2. There is at least one torrent site in Prowlarr (see below).
3. There is a library per kind: movies, series, music or videos.

## Adding a torrent site

1. /beheer → Movie/series download → Torrent sites → **Add a torrent site**, search the site by
   name.
2. Fill in the fields. A secret field (password, API key, cookie) never comes back to the
   browser: you only see whether it is filled in. Leaving it empty on save keeps the old value.
3. Save. Prowlarr tests the site right away. If that fails, nothing is saved and you see
   Prowlarr's reason (error `arr_indexer_invalid`), e.g. "Logging in to the site failed".
4. **Test all sites** tests every site that is on. A site Prowlarr temporarily disabled after
   errors is shown in the list as "temporarily disabled by Prowlarr after errors".

The list of all sites Prowlarr knows is large (±10 MB). The app keeps it in memory for an hour. A
site that just arrived in a Prowlarr update can thus take up to an hour to appear; a restart of
the API clears the list right away.

## What happens to a download

1. The admin chooses a release. qBittorrent gets it in the platform's category with the tag
   `hand-<id>` (the followed titles of Movie/series download use `platform-<id>`).
2. Every minute the app looks at the state in qBittorrent. While something runs, the page
   refreshes every 5 seconds and shows progress, speed, remaining time and seeders.
3. Once the download has been done for two minutes, the app stages it in `import/arr/<id>/`:
   movies as `Title (Year)/`, series as `Series/Season 01/`, music and videos with the folders of
   the torrent. That happens with a hard link, or with a copy when that is not possible (as in the
   cluster).
4. The torrent is removed from qBittorrent, the download from the download folder (no seeding),
   and the media import moves everything to the chosen library.
5. The request (if there is one) is set to "done".

## Messages and what you do

| On the page | What is going on | What you do |
| --- | --- | --- |
| "This search result had expired and was fetched again" | A search result lives 30 minutes, only in the API's memory; after a restart or failover it is gone (`arr_torrent_expired`). | The page already searched again: choose the release once more. |
| Failed · no longer in qBittorrent | The torrent has been gone from qBittorrent for more than 10 minutes (deleted by hand, or qBittorrent lost it after failover). | Choose again. A request is back to waiting. |
| Failed · qBittorrent reports an error | qBittorrent cannot continue (e.g. the download folder). The torrent and its files are gone. | Check the download folder in qBittorrent and choose again. |
| Failed · nothing usable in the download | For movies and series: no video (only a sample, or an archive). | Choose another release. |
| Downloading · staging failed: … | Staging failed, usually a full disk. The download stays and the app retries every minute. | Free up space; then it continues by itself. Or stop it. |
| Failed · import: … | The media import refused (e.g. the library no longer has a folder). | Check /beheer → Media → Import for the reason. |
| Downloading without progress | No seeders. The app does not stop it itself (a human chose it). | Stop it and choose a release with more seeders. |

If the import leaves something in staging (e.g. a file "in use"), the app retries every hour, for
a day. Whatever is still in `import/arr/<id>/` after that can be imported by hand via /beheer →
Media → Import.

## Stopping and cleaning up

- **Stop** (a running download): the torrent and what it already fetched are removed from
  qBittorrent. A request is back to waiting.
- **Remove from list** (a finished, failed or stopped download): only the line goes. What is
  already in a library stays.
- The list shows the downloads of the last 30 days and everything still running.

## In the cluster

- qBittorrent's download folder is a local folder of the node. On failover a running download on
  the old node is gone: after 10 minutes it becomes "no longer in qBittorrent". Then choose it
  again.
- Search results are gone after failover too; the page then searches again by itself.
- Whatever is already imported is safe in SeaweedFS.

## Logs

The app logs (`dc logs --tail 200 platform`, with `dc` from `infra/single/README.md`; in the
cluster on the node with the VIP) have every step under `platform.arr.torrents`: "gekozen voor",
"mislukt:", "klaarzetten mislukt:", "geïmporteerd in". A key or password is never in them.

## Back to a version without Torrents

The tables come with migration 0024. Back to 0023 goes with `db-downgrade 0023` as in
[zoeken.md](zoeken.md). The page then empties: the requests in own words and the list of
self-chosen downloads. What is already in a library stays. The torrent sites are in Prowlarr
itself and stay too.
