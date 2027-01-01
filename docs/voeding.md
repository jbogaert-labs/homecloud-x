# Nutrition (plugin `voeding`, the nutrition part of wger)

13-12: wger must be able to go, so its nutrition part too. A plugin of its own (on or off
separately), the **Nutrition** tab in Sport next to Activities and Workouts (`docs/workouts.md`).

## What it does

- **Diary**: per day what you ate (time, meal, amount in grams or portions), with the totals
  against the goals of your plan (energy, protein, carbohydrates, fat, fibre). Planned meals of
  the plan can be marked as eaten in one click.
- **Foods**: values per 100 g (or ml): energy, protein, carbohydrates (of which sugars), fat (of
  which saturated), fibre, salt, and a portion (e.g. 1 slice = 35 g). Favourites and what you eat
  often are on top. Search in **Open Food Facts** (open database, no key; server-side, User-Agent
  without user data) or by **barcode** (camera via BarcodeDetector in Chrome on Android, or type
  the digits).
- **Plans** (wger: nutrition plans): goals per day, from/until, tracking only or with fixed meals
  (name, time, foods with grams). The plan of a day is the most recent plan running on that day.
- **Overview**: energy per day and the average against the goals (7 to 365 days).
- Energy use per day (BMI, Mifflin-St Jeor) is under Workouts → Body.

## Import from wger

Sport → Nutrition → **Import from wger** (address + API key, not stored):

| wger | becomes |
| --- | --- |
| `nutritionplan` | plan: name (`description`), goals, tracking only, start and end |
| `meal` + `mealitem` | meals of the plan in the order of their time, grams (a portion via `ingredientweightunit` becomes grams) |
| `nutritiondiary` | diary: day, time, meal, grams, note |
| `ingredient/{id}` | food (source wger; sodium × 2.5 = salt); the same barcode as an own food becomes that one |

Importing again creates no duplicates (plans and diary remember their `wger_id`; meals of a plan
are replaced). The dialog shows **in wger** next to **here** per kind.

wger 2.6 replaced the numbers of plans, meals and diary lines by UUIDs; an id of wger is kept as
text (migration 0085). An import with HomeCloud-X 0.11.2 or older from wger 2.6 or later brought
nothing: update and import again. See `docs/workouts.md` for what to mind when wger itself was
upgraded between two imports.

## Technical

- Server: `api/app/routers/voeding.py` (`/api/v1/voeding`), `api/app/voeding/off.py` (Open Food
  Facts), `api/app/voeding/wger.py`. Tests: `api/tests/test_voeding.py`,
  `e2e/test_workouts_meer_web.py`.
- Tables (migration 0064): `food_item`, `food_plan`, `food_meal`, `food_meal_item`, `food_log`.
  Migration 0085: the `wger_id` columns hold text. They stay when the plugin is off. A food that is in the diary or a plan is only removed after
  confirmation (`?force=true`; those rows go with it).
- Web: `web/src/voeding/` (one lazy chunk on `/sport/voeding/:view?`).
- Firewall: `world.openfoodfacts.org` (443) for search and barcodes.
