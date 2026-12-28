# Workouts (plugin `workouts`, replaces wger)

8-12: Sport gets two tabs. **Activities** is the existing tracker for GPX and TCX (plugin
`sport`, `docs/sport.md`); **Workouts** is the replacement of [wger](https://wger.de): tracking
strength training. Both are a plugin of their own and each can be on or off separately; the tabs
only show when at least two are on. When only Workouts is on, Sport opens Workouts right away.
13-12: everything of wger added so wger can go, plus own extras; the nutrition part is the
separate plugin `voeding` (tab Nutrition, `docs/voeding.md`).

## What it does

- **Exercises**: 56 default exercises (Dutch and English, per category: chest, back, legs,
  shoulders, arms, abs, cardio, other; with equipment) for everyone, and own exercises per user.
  Per exercise you record weight and reps, reps only, time or distance. Nobody can change a
  default exercise; an own exercise that is in a routine or session cannot be removed.
- **Routines** (wger: routines): days (Push, Pull, Legs, …) with exercises and per exercise the
  sets, reps ("8-12" is allowed), the weight and the rest. Archiving hides a routine when starting.
- **Sessions** (wger: workout sessions and logs): start empty or from a day of a routine; then the
  sets are ready (weight from the routine, otherwise what you did last time). Per set weight, reps
  (or seconds or metres), RIR and done. The page saves by itself (1.5 s after a change) and shows
  per exercise what you did last time. Start, end, impression (hard, normal, good) and notes.
- **Progress** per exercise: the heaviest set, the estimated maximum (Epley, up to 12 reps), the
  volume and the most reps per session, with records and a chart.
- **Overview**: sessions per week (12 weeks), totals, last weight, quick start per day.
- **Body**: weight per day (chart, csv import, also the wger export) with BMI and energy use
  (Mifflin-St Jeor × activity), **body measurements** per kind (waist, chest, body fat, … with
  unit and chart) and **progress photos** (in Files under Sport/Voortgangsfoto's, with previews;
  compare two side by side).

## Everything of wger, and more (13-12)

- **Muscles**: every exercise has primary muscles and assisting muscles (17 groups); the 56
  default exercises already have them. Search and filter by muscle, and by other names (aliases).
- **Routines**: supersets (same letter = alternate), RIR per exercise, start and end date, on which
  weekdays each day falls, copying, **templates** (5×5, full body, push/pull/legs, upper/lower,
  home without equipment), in your calendar (iCal, `GET /routines/{id}/ical`) and print or pdf
  (via the browser).
- **Progression** (better than wger's weekly rules): per exercise `linear` (+x kg when all sets
  succeeded), `double` (first reps up to the top of "8-12", then +x kg) or `week` (every n weeks
  +x kg). When starting the server computes the weight (`app/workouts/progress.py`).
- **Gym mode**: one exercise at a time with large input fields; ticking off starts the **rest
  timer** (rest from the routine, otherwise the default rest; beeps and vibrates at the end) and
  moves to the next exercise in a superset. **Plate calculator**: which plates per side (bar and
  plates in the settings).
- **Records**: after finishing a notification per new record (heaviest set, estimated 1RM, most
  reps; the first time does not count).
- **Calendar**: per month the sessions, the planned days (from the weekdays of your routines),
  your weight and (with the plugin sport) your activities.
- **Statistics**: sets and volume per muscle with a **muscle map** (assisting muscle = half a
  set), streak of weeks in a row, total lifted, average duration, what you do most often.
- **Trophies** (21, computed, no table): number of sessions, streaks, tonnes, early bird, night
  owl, weekend, bench press your own weight, squat 1.5×, deadlift 2×, weighed 30 times.
- **Settings** per user (setting `workouts:<id>`): kg or lb (stored is always kg), height, birth
  year, sex, activity, goal per week, bar, plates, rest, sound.
- **Export**: all sets, weight and measurements as csv, or everything as json.

Deliberately not: wger's gym management functions (gyms, members, contracts) and wger's public
exercise database with photos.

## Importing from wger

Sport → Workouts → **Import from wger**: the wger address and the API key (in wger: your name →
Settings → API key, `/user/api-key`). The key is not stored. Via the REST API v2:

| wger | becomes |
| --- | --- |
| `weightentry` (in kg or lb according to `userprofile`) | body weight (kg); of several entries on one day the last one stays |
| `routine` + `routine/{id}/structure` (wger 2.3+) | routines: days (not rest days), sets/reps/weight/rest of the first week; repetitions in another unit keep it ("60 s", "3 km") |
| `workoutsession` | sessions: start, end, notes, impression, the day of the routine |
| `workoutlog` | sets: reps (or seconds/metres according to the unit), weight (lb → kg), RIR, rest; a set "until failure" keeps its repetitions, with RIR 0 |
| `exerciseinfo/{id}` | the same name as a default or own exercise becomes that one, also when only the plural or the punctuation differs ("Chin-ups" is "Chin-up"); otherwise an own exercise (Dutch name, otherwise English; category, equipment and muscles). An own exercise that is only logged in seconds or metres becomes a time or distance exercise |
| slots with more exercises, `rir_configs`, `start`/`end` | supersets, RIR, start and end of the routine |
| `measurement-category` + `measurement` | body measurements; a part of a group gets the name of its group ("Blood pressure: Systolic") |
| `gallery` | progress photos (the image goes to Files; only from the same host as wger) |

Sets without session come together in one session per day. Importing again duplicates nothing: a
session remembers its wger session (`wger_id`), a routine is replaced, weight per day overwritten,
measurements per day overwritten, photos remember their `wger_id`. A session that is already here
is left as it is, also when it changed in wger. A wger older than 2.3 has no routines in the API:
then routines do not come along. Nutrition is imported in Sport → Nutrition (`docs/voeding.md`).

Checked against wger 2.3, 2.4, 2.5, 2.6, 2.7 and a development build of 2.8:

- wger 2.6 replaced the numbers of sessions, sets, measurements and everything in nutrition by
  UUIDs. An id of wger is therefore kept as text (migration 0085). An import with HomeCloud-X
  0.11.2 or older from wger 2.6 or later brought no body measurements and no nutrition: update and
  import again, what was missing is added.
- wger 2.7 keeps the body weight as a measurement category of its own. It arrives as body weight
  and not a second time as a body measurement. Categories without values of their own are not
  imported: groups such as blood pressure, and what wger calculates itself (BMI, one-rep max).
- Units other than kg and lb (plates, km/h, mph) are not a weight here: such a set keeps its
  repetitions, without a weight.
- The upgrade of wger itself from 2.5 to 2.6 gives its existing rows a new id. If you imported
  before that upgrade and import again after it, sessions, measurement kinds, nutrition plans and
  diary lines come a second time. Import once, after the upgrade of wger.

After importing the dialog shows per kind **in wger** next to **here**, to compare before you turn
wger off (sessions can be more here: sets without session become one session per day).

### Turning wger off (only after the maintainer's ok)

1. Backup of wger (database dump and the folder `media`).
2. Sport → Workouts → Import from wger, and Sport → Nutrition → Import from wger.
3. Compare the columns in wger and here; check a few sessions, routines and photos.
4. Only then stop wger (and remove it after a while); keep the backup.

## Technical

- Server: `api/app/routers/workouts.py` and `workouts_meer.py` (`/api/v1/workouts`),
  `api/app/workouts/` (standard.py: default exercises with fixed uuid5 ids, muscles and
  templates; stats.py: 1RM and volume; progress.py: progression; photos.py: photos to Files;
  wger.py: import). Tests: `api/tests/test_workouts.py` (with a fake wger),
  `test_workouts_meer.py`, `test_workouts_progress.py`, `test_migration_0085.py`,
  `e2e/test_workouts_web.py`, `e2e/test_workouts_meer_web.py`.
- Tables (migration 0058): `workout_exercise`, `workout_routine`, `workout_routine_item`,
  `workout_session`, `workout_set`, `body_weight`. Migration 0063: columns for muscles, supersets,
  RIR, progression, planning and rest, and the tables `workout_measure_cat`, `workout_measure`,
  `workout_photo`. Migration 0085: the `wger_id` columns hold text. They stay when the plugin is
  off.
- Web: `web/src/workouts/` (one lazy chunk on `/sport/workouts/:view?/:id?`), the tabs in
  `web/src/sport/SportTabs.tsx`.
