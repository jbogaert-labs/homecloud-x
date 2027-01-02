# Workouts (plugin `workouts`, replaces wger)

8-12: Sport gets two tabs. **Activities** is the existing tracker for GPX and TCX (plugin
`sport`, `docs/sport.md`); **Workouts** is the replacement of [wger](https://wger.de): tracking
strength training. Both are a plugin of their own and each can be on or off separately; the tabs
only show when at least two are on. When only Workouts is on, Sport opens Workouts right away.
13-12: everything of wger added so wger can go, plus own extras; the nutrition part is the
separate plugin `voeding` (tab Nutrition, `docs/voeding.md`).
28-12: a comparison with a real wger (2.3 to 2.8) showed what was still missing; that is added
too, see "What wger still had".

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
- **Body**: weight (chart, csv import, also the wger export) with BMI and energy use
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

## What wger still had (28-12, migration 0086)

- **Kinds of sets**: warm-up, drop set, myo-reps, partial, forced, tempo, isometric and jump, per
  set of a session and per exercise of a routine (one letter next to the set number). A warm-up
  counts for no record, volume, statistic or progression; the other kinds count as a normal set.
- **A weight that is no mass**: per exercise of a session or routine the weight can be a number
  of **plates** (a machine) or a **speed** in km/h or mph (a treadmill). The number is kept as it
  is and counts for no record, estimated maximum or volume.
- **Every value of a set**: an exercise shows the fields of its kind, and any other field can be
  added per exercise (a weight with a plank, metres with a sled push). A value that is there is
  always shown.
- **Kinds of days**: EMOM, AMRAP, HIIT, Tabata, EDT, RFT and AFAP per day of a routine, with an
  explanation on the session page. The sets are logged as on any other day.
- **Own templates**: save a routine as a template, rename or delete it, **share** it with the
  other users of this server, and make a routine from an own or a shared template. A template
  is not in the list of routines and not in the calendar.
- **Several weigh-ins and measurements a day**, each with a time. The weight chart has the
  average of 7 and 30 days, a trend (kg per week) and a period; with a measurement named Waist
  (or Taille) in cm the weight page shows the waist-to-height ratio.
- **Measurements**: a group per kind (blood pressure with its upper and lower value), an order
  of your own, and bars instead of a line for totals per day (steps, sleep).
- **Start screen**: choose the blocks (numbers, goal of the week, sessions per week, start a
  session, latest sessions, body weight, latest measurements) and their order.
- **A session without a connection**: an open session keeps working when the connection drops.
  The sets are kept on the device (localStorage, per user and session) and sent when the
  connection is back, or the next time Workouts is opened with a connection. Starting a session
  needs a connection.
- **Reminders** (off by default, Workouts → Settings): after so many days without a weigh-in,
  and so many days before a routine ends. They go through the notification centre (the bell,
  and with the plugins for push and mail also there), once each, between 8 and 21 o'clock.

Deliberately not: wger's gym management functions (gyms, members, contracts), wger's public
exercise database with photos and videos, a live link with Apple Health or Health Connect (that
needs an app on the phone; the csv import and the wger import cover the history), and an API
that imitates wger's.

## Importing from wger

Sport → Workouts → **Import from wger**: the wger address and the API key (in wger: your name →
Settings → API key, `/user/api-key`). The key is not stored. Via the REST API v2:

| wger | becomes |
| --- | --- |
| `weightentry` (in kg or lb according to `userprofile`) | body weight (kg): every weigh-in of a day, with its time |
| `userprofile` | height, year of birth, sex, kg or lb and the two reminders, only where the profile here is still empty |
| `routine` + `routine/{id}/structure` (wger 2.3+) | routines: days (not rest days) with their kind (EMOM, AMRAP, …), sets/reps/weight/rest of the first week, the kind of set, a weight in plates, km/h or mph; repetitions in another unit keep it ("60 s", "3 km") |
| rules for the weeks after the first (`weight_configs`, `repetitions_configs`) | a progression where there is one that does the same: the same step every iteration becomes `week`, a step that waits until the sets were reached becomes `linear`. Other rules (in percent, once, lowering) are counted and reported, not imported |
| `templates` and routines marked as template | own templates (not shared) |
| `workoutsession` | sessions: start, end, notes, impression, the day of the routine |
| `workoutlog` | sets: reps (or seconds/metres according to the unit), weight (lb → kg; plates and a speed keep their number), RIR, rest, and the kind of set of its entry in the routine; a set "until failure" keeps its repetitions, with RIR 0 |
| `exerciseinfo/{id}` | the same name as a default or own exercise becomes that one, also when only the plural or the punctuation differs ("Chin-ups" is "Chin-up"); otherwise an own exercise (Dutch name, otherwise English; category, equipment and muscles). An own exercise that is only logged in seconds or metres becomes a time or distance exercise |
| slots with more exercises, `rir_configs`, `start`/`end` | supersets, RIR, start and end of the routine |
| `measurement-category` + `measurement` | body measurements: every value with its time; a part of a group gets that group ("Blood pressure"), and steps, energy, distance and sleep are drawn as bars |
| `gallery` | progress photos (the image goes to Files; only from the same host as wger) |

Sets without session come together in one session per day. Importing again duplicates nothing: a
session remembers its wger session (`wger_id`), a routine is replaced, weigh-ins and measurements
are overwritten per moment, photos remember their `wger_id`. A wger older than 2.3 has no
routines in the API: then routines do not come along. Nutrition is imported in Sport → Nutrition
(`docs/voeding.md`).

A session that is already here is left as it is, also when it changed in wger. The checkbox
**Also write sessions again that were imported before** (`refresh`) writes them again as wger
has them now: use it once after an update that imports more (the rest per set, the kind of set,
a weight in plates, the right start time on SQLite). What was changed here in those sessions is
lost; sessions made here stay. It also moves an own exercise to the default exercise of the same
name, and puts the measurement kinds in the order of wger with their chart.

**A wger on the home network.** The import refuses an address on the home network for a user who
is no administrator (`app/netguard.py`). An administrator can name one wger address for everyone:
Admin → Plugins → Workouts → *wger address for everyone* (option `wger_url`). Both import dialogs
then open with that address, and every user may import from it with their own API key.

Checked against wger 2.3, 2.4, 2.5, 2.6, 2.7 and a development build of 2.8:

- wger 2.6 replaced the numbers of sessions, sets, measurements and everything in nutrition by
  UUIDs. An id of wger is therefore kept as text (migration 0085). An import with HomeCloud-X
  0.11.2 or older from wger 2.6 or later brought no body measurements and no nutrition: update and
  import again, what was missing is added.
- wger 2.7 keeps the body weight as a measurement category of its own. It arrives as body weight
  and not a second time as a body measurement. Categories without values of their own are not
  imported: groups such as blood pressure, and what wger calculates itself (BMI, one-rep max).
- A weight in plates, km/h or mph keeps its number and its unit; a set "with body weight" has no
  weight.
- The upgrade of wger itself from 2.5 to 2.6 gives its existing rows a new id. An import from
  before that upgrade is recognised after it: a session by its start (and its routine), a
  measurement kind by its name and unit (and its values), a nutrition plan by its name and
  start, a diary line by its moment, food and amount. Nothing comes a second time. Checked by
  upgrading a real wger 2.5 with data to 2.6 between two imports.
- That upgrade also gives the sets a new id that no longer tells in which order they were
  logged. Sets with the same time come in the order wger itself lists them (by repetitions, then
  weight). A session that was imported before the upgrade keeps its order, unless it is written
  again with the checkbox above.
- The long lists (sets, sessions, measurements, weigh-ins, diary) are asked sorted by id, so a
  row cannot be skipped or come twice between two pages.

After importing the dialog shows per kind **in wger** next to **here**, to compare before you turn
wger off (sessions can be more here: sets without session become one session per day).

### Turning wger off (only after the maintainer's ok)

1. Backup of wger (database dump and the folder `media`).
2. Sport → Workouts → Import from wger, and Sport → Nutrition → Import from wger. Every user
   does this with their own API key. If you imported with an earlier version, tick the checkbox
   to write earlier imports again.
3. Compare the columns in wger and here; check a few sessions, routines and photos.
4. Only then stop wger (and remove it after a while); keep the backup.

## Technical

- Server: `api/app/routers/workouts.py` and `workouts_meer.py` (`/api/v1/workouts`),
  `api/app/workouts/` (standard.py: default exercises with fixed uuid5 ids, muscles and
  templates; stats.py: 1RM and volume; progress.py: progression; photos.py: photos to Files;
  kinds.py: kinds of sets and days, units of a weight; reminders.py: the two reminders;
  wger.py: import). Tests: `api/tests/test_workouts.py` (with a fake wger),
  `test_workouts_meer.py`, `test_workouts_progress.py`, `test_workouts_parity.py`,
  `test_wger_parity.py`, `test_migration_0085.py`, `test_migration_0086.py`,
  `e2e/test_workouts_web.py`, `e2e/test_workouts_meer_web.py`, `e2e/test_workouts_parity_web.py`.
- Tables (migration 0058): `workout_exercise`, `workout_routine`, `workout_routine_item`,
  `workout_session`, `workout_set`, `body_weight`. Migration 0063: columns for muscles, supersets,
  RIR, progression, planning and rest, and the tables `workout_measure_cat`, `workout_measure`,
  `workout_photo`. Migration 0085: the `wger_id` columns hold text. Migration 0086: `set_type`
  and `weight_unit` on sets and routine items, `is_template`, `shared` and `day_types` on
  routines, `group_name` and `chart` on measurement kinds, and a `time` on weigh-ins and
  measurements (unique per owner or kind, day and time). They stay when the plugin is off.
- Settings per user: `workouts:<id>` also holds `remind_weigh_days`, `remind_routine_days` and
  `home` (the blocks of the start screen); `workouts-reminded:<id>` remembers which reminder
  went.
- Web: `web/src/workouts/` (one lazy chunk on `/sport/workouts/:view?/:id?`), the tabs in
  `web/src/sport/SportTabs.tsx`. `offline.ts` keeps an open session on the device, `home.ts` the
  blocks of the start screen, `trend.ts` the averages and the trend of the weight.
