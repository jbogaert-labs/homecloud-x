# Home (plugins `thuis` and `thuis-*`)

A new tab **Home** in the top menu (7-12), for everything around the household. Each part is its
own plugin (Admin → Plugins), on by default unless noted; off = no routes, no tasks, no menu item. All parts
need the base plugin `thuis`.

| Plugin | Page | Replaces | What |
| --- | --- | --- | --- |
| `thuis` | `/thuis` | – | Overview, reminders, calendar "Thuis", task `app.thuis.herinneringen:loop` |
| `thuis-voertuigen` | `/thuis/voertuigen` | LubeLogger | Fuel and charging, maintenance, repairs, inspection, insurance, consumption, costs per year, planning, parts, report, sharing |
| `thuis-planten` | `/thuis/planten` | Plant-it | Diary (12 kinds + measurement), status, care, plant guide, winter rest, photos, tabs Diary and Overview, CSV export |
| `thuis-inventaris` | `/thuis/inventaris` | Homebox | Things with location, serial number, receipt and warranty |
| `thuis-onderhoud` | `/thuis/onderhoud` | – | Recurring chores (every N days/weeks/months/years) |
| `thuis-kosten` | `/thuis/kosten` | – | Subscriptions and fixed costs, per month/year, contract end with notice period |
| `thuis-recepten` | `/thuis/recepten` | Mealie, Nextcloud Cookbook | Recipes (also from a website via JSON-LD or microdata), categories and labels, tools, nutrition, scaling, kitchen timer, printing, shopping list, weekly menu, export as Cookbook zip |
| `thuis-documenten` | `/thuis/documenten` | – | Document vault: identity card, driving licence, policies… with expiry date |
| `thuis-winkelkaarten` | `/thuis/winkelkaarten` | – | Loyalty cards to show at the checkout, off by default, see `docs/winkelkaarten.md` |
| `thuis-verbruik` | `/thuis/verbruik` | – | P1 meter and other sensors from Home Assistant, per hour/day/week/month/year |

## Storage

One migration (0049) for all parts: `home_item` (a thing: kind + JSON data), `home_log` (the log
per thing: fuel, water, done, meter reading…), `home_reminder` (reminders) and `net_result`
(Network test). The fields per kind are in `api/app/thuis/kinds.py`; the routes are created per
part by `app/thuis/crud.py`.

Photos and files of a thing are simply in **Files → Thuis → <part> → <name>** (created on the
first upload), so they count towards quota, backups, sharing and search.

## Reminders

- Fixed reminders follow the thing itself (inspection, insurance, maintenance every N months,
  watering and fertilising from the last time, warranty, payments, contract end, expiry date of a
  document). They adapt when the data or the log change.
- Own reminders can be added, one-off or recurring.
- In advance (lead days), on the day itself and when it is overdue there is one notification
  (bell), and via the core hook `notification_added` also ntfy/mail when the user has that on.
- With the option **agenda** (on by default) and the plugin `agenda` every reminder is also an
  all-day appointment in the calendar "Thuis" (CalDAV, so on the phone too).

## Importing

- **LubeLogger**: directly via the API (address + user/password or API key; admin only):
  vehicles, fuel-ups (charging for an electric vehicle), maintenance, repairs, upgrades, taxes,
  odometer readings, attachments, reminders, the planner and supplies. A reminder on the odometer
  becomes a planned job. Or a CSV export per vehicle. Importing again creates no duplicates.
- **Plant-it** (server 0.x): directly via the API (address + API key; admin only): plants with
  status and end date (dead/gifted → archive), botanical info and care, the whole diary (all 12
  kinds), reminders (water/fertilise/mist/repot → the plant's fixed rhythm, the rest own
  reminders), photos with date and description, and the avatar as main photo. Without reminder the
  watering frequency is estimated from the last waterings; then the plant guide fills in what is
  still empty. Or a CSV (also our own export). Plant-it 1.0 is a standalone Android app without
  server and without export: cannot be imported.
- **Homebox**: a CSV export (columns `HB.*`) or own columns.
- **Recipes**: an address of a recipe site (schema.org/Recipe in JSON-LD, otherwise microdata).
- **Nextcloud Cookbook** (`app/thuis/cookbook.py`): Cookbook stores each recipe as folder
  `Recipes/<name>/` with `recipe.json` (schema.org) and `full.jpg`. Whoever already brought their
  Nextcloud files to Files chooses that folder (or one recipe folder): each recipe.json becomes a
  recipe, full.jpg the photo (copied to Thuis/Recepten/<name>/foto.jpg). If Cookbook still runs,
  it also works via its API (`/index.php/apps/cookbook/api/v1/recipes`, user + app password; admin
  only). Both remember the Cookbook id (`source` = `cookbook:<id>`): importing again duplicates
  nothing, not even between both ways.
- **Exporting back**: `GET /api/v1/thuis/recepten/export` gives a zip in Cookbook's shape
  (`<name>/recipe.json` + `full.jpg`), which Cookbook, Mealie and Tandoor can read; one recipe:
  `GET /api/v1/thuis/recepten/{id}/recipe.json`.

## Vehicles

- **Service by odometer** (`app/thuis/voertuig.py`): with "Service every (km)" the next service is
  the last one plus that distance. A reminder needs a day, so it is estimated from what was driven
  in the last year (at least two readings, a week apart). Every new reading moves the estimate;
  that alone does not notify again, passing the mark does. It works next to "every (months)".
- **Planning** (`/thuis/voertuigen/planning`): jobs per vehicle in the columns planned, in progress
  and testing. A date or an odometer reading gives a reminder, whichever comes first. *Done* puts
  the job in the log of the vehicle and takes it off the board.
- **Parts** (`/thuis/voertuigen/onderdelen`): what is in stock, for one vehicle or for any, with a
  warning when it runs low. *Use a part* on a log entry takes it out of stock and adds its price to
  the cost. Deleting that entry does not put the part back.
- **Charging**: a log of kWh. Consumption (kWh/100 km) is worked out between two charges to the
  same level, the way litres are between two full tanks. Fuel-ups of an electric vehicle count as
  kWh too.
- **Attachments**: files from the folder of the vehicle, linked to a log entry.
- **Report**: the maintenance record, to print or save as PDF, with or without costs, and the whole
  log as CSV.

Routes: `app/routers/thuis_voertuigen.py` and `app/routers/thuis_voertuigplan.py`. Jobs and parts
are `home_item` rows of the kinds `vehicle_task` and `vehicle_part`.

## Sharing

The owner shares a vehicle or plant with a person or a group (table `home_share`, migration 0077,
`app/thuis/delen.py`), to look at or to keep up together (fields, log, planning, parts, files).
Archiving, deleting and sharing stay with the owner. The folder in Files is shared along with the
same permission and that ends with the sharing. Whoever has *Reminders* on also gets the
notifications; the calendar "Thuis" stays that of the owner. Parts that belong to no vehicle are
only visible to their owner.

## Plants (Plant-it replacement)

Comparison with Plant-it and what was added: see the PR "Plants: everything of Plant-it and more".

- **Status** (bought, planted, alive, gifted, dead) + end date. Dead or gifted = no more
  reminders.
- **Care**: light, humidity, temperature min/max, pH min/max, toxic to cats and dogs, family,
  genus, synonyms.
- **Plant guide** (`app/thuis/plantgids.py`, `GET /api/v1/thuis/planten/gids?q=`): ~65 common
  indoor, balcony and garden plants with guideline values and a tip (NL/EN), built in: no internet
  and no API key (Plant-it uses Trefle/FloraCodex). Only fills empty fields.
- **Rhythms**: water, fertilise and mist every so many days, repot every so many months, from the
  last time. **Winter rest** (Nov–Feb): water and mist at double the interval, fertilising moves
  to 1 March.
- **Diary** of all plants (`GET .../dagboek?plant=&soort=&van=&tot=`), **Overview**
  (`GET .../overzicht`: plants per status and location, events per kind), **growth** (log
  "meting" with the height in cm), **CSV export** (`GET .../export.csv`, can be read back).
- Bulk: water or fertilise several plants at once (`POST .../water {ids, kind}`).
- Weather (plugin `weer`): frost, heat and rain for outdoor plants (location with "buiten",
  "tuin"…).

## Usage (Home Assistant)

Plugin options `ha_url` (e.g. `http://192.168.x.x:8123`) and `ha_token` (long-lived access token,
secret). Per meter you choose a sensor; the task reads the value every 15 minutes. "History from
Home Assistant" fetches the recorder history (up to HA's retention period). Counters (kWh, m³)
show the difference per period, power (W) the average and the maximum.
