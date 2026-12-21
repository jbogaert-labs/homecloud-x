# Dashboard with widgets (plugin `dashboard`)

Request from Jonas (6-12): a dashboard with widgets. Tab **Dashboard** at the front of the menu
(`/dashboard`), with its own layout per user.

## Widgets

| Kind | What | Condition |
|------|------|-----------|
| `clock` | clock and date | |
| `continue` | continue watching and next episode | media |
| `newmedia` | new in media | media |
| `recent` | recent files | not a guest |
| `agenda` | today in the calendar | plugin agenda, not a guest |
| `tasks` | today's tasks | plugin agenda, not a guest |
| `notices` | notifications (refreshed every minute) | |
| `storage` | my storage and quota | not a guest |
| `links` | shortcuts: one per line `Name \| address` (http(s) or a path in the app) | |
| `note` | note (free text) | |
| `system` | system status (every minute) | admin |

**Customise**: add widgets, move them forward/back, size (small, medium, full width), title and
options, remove. **Reset to default** clears your own layout.

## Storage

Setting `dashboards` = `{user_id: {"widgets": [{id, type, size, options}]}}`, no migration.
`GET/PUT /api/v1/dashboard`. The server does not know the kinds (only shape and limits: at most 40
widgets, 10 options of 4,000 characters); the web app skips an unknown kind. A new widget is
therefore web only: a line in `KINDS` (`web/src/dashboard/layout.ts`), a branch in `body()` and
the texts.
