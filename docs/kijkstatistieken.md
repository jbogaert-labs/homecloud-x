# Watch statistics (plugin `kijkstatistieken`)

Who watched what, when and on which device. Replaces Tautulli.

## What it does

**Watch statistics** in the main menu (Media):

- **Overview**: the number of plays, the time watched and the viewers in a period, the time per day
  (per week or month for a long period), the most watched films, shows and videos, the devices, the
  hours and days people watch, and how it was played: direct, repackaged or transcoded, and why.
- **History**: every play with search and a filter, an export as CSV, and for administrators the IP
  address and removing a line.

Administrators see everyone and can choose a viewer. Others only see themselves, without IP
addresses. Guests have no access. Music has its own statistics in the music player.

## Settings (*Admin → Plugins → Watch statistics*)

| Setting | Default | |
|---|---|---|
| Keep (days) | 0 | 0 keeps everything |
| Keep the IP address | on | off also removes the addresses that were kept earlier |
| Notify when someone starts watching | off | for administrators, after half a minute of watching |
| Notify when someone stops watching | off | for administrators |

## How

- `app/kijkstatistieken.py`: the task looks at the open media sessions of its own process every 10
  seconds and compares the watch progress with the previous round. The players do not have to do
  anything, and nothing is kept while the plugin is off.
- A play is kept after 30 seconds of watching. Going on with the same file within 10 minutes, also
  after a change of quality, is the same play. Pauses and skipped parts do not count.
- A public link has no watch progress; there the time counts in which the player asked for more.
- `play_log` (migration 0073) has a copy of the title, so the history stays when a file is gone. It
  goes with the account of the viewer.
- `app/routers/kijkstatistieken.py`: the API under `/api/v1/kijkstatistieken`.
- Web: `web/src/kijkstatistieken`, with the charts of Insights.
