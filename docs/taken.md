# Tasks (plugin `taken`)

As of 7-12-2026. Request from Jonas: replace Microsoft To Do, with all functions and the existing
tasks, so To Do can go. The plugin hangs on the calendar (`requires=("agenda",)`): a task list is
a calendar that only holds tasks, a task is a VTODO. That way Tasks.org (with DAVx⁵) and
Thunderbird keep seeing the same tasks via CalDAV, as before with Calendar → Tasks.

## What it does

- **Tasks** in the main menu (group Start), page `/taken`:
  - on the left the **smart lists** My Day, Important, Planned, Assigned to me, All and Completed
    (on or off in Settings, empty ones optionally hidden automatically), the default list
    **Tasks** and your own and shared lists, in **groups** (per user);
  - in the middle the tasks with a round checkbox, a star and a line with the list, My Day, steps
    ("1 of 3"), due date (red when overdue), reminder, repeat, note, attachments, categories and
    to whom it is assigned; completed tasks under **Completed** (collapsible or hidden per list);
  - on the right the **detail pane**: title, **steps** (tick off, rename, move, promote to task),
    My Day, **reminder** (later today, tomorrow, next week, or a date and time), **due date**
    (today, tomorrow, next week, or a date), **repeat** (daily, weekdays, weekly, monthly, yearly
    or custom: every n days/weeks/months/years, on which days, a number of times),
    **categories**, **assign** (in a shared list), **attachments** and a **note**; at the bottom
    move, copy and delete.
- **My Day** starts empty every day; what was in it yesterday is under **Suggestions** (with what
  is overdue, due today, coming soon and recently added). Option: tasks due today (or earlier)
  go into My Day automatically.
- **Planned** in groups: Earlier, Today, Tomorrow, Later this week, Later.
- **Sorting** per list (own order, importance, due date, alphabetical, creation date); **own
  order** by dragging (or Alt+arrow up/down). Dragging a task to a list in the sidebar moves it;
  to My Day, Important or Planned turns that on.
- **Context menu** (right-click, long press, Shift+F10) on a task: My Day, important, completed,
  due today/tomorrow, remove due date, move to, copy to, delete.
- **List menu**: rename, colour, to group, share (like a calendar: read or edit, with someone or a
  group), leave list, make a copy, print, export (JSON, CSV for Excel), hide completed, delete.
- **Search** in title, note, categories and steps, across all lists.
- **Reminders** arrive as a notification in the platform (and via ntfy or mail when those plugins
  are on), to whoever the task is assigned to, otherwise to everyone who sees the list.
- **Completing a recurring task** works like in To Do: this task is done (without recurrence) and
  a new one appears for the next time, with the steps open again and the reminder shifted along.
- **Assigning** in a shared list gives the other a notification ("… assigned you a task").
- Settings as in To Do: new tasks at the top, starred tasks at the top, confirm before deleting,
  the smart lists.
- Shortcuts on the page: N (add task), / (search), Shift+N (new list), Shift+D (My Day), Escape
  (close details).
- What someone else does in a shared list (or you in another tab) appears right away (event
  `taken`); what Tasks.org or Thunderbird do via CalDAV you see when you come back to the tab or
  after two minutes.

## How

- A **list** is a `DavCollection` (kind calendar) with `components="VTODO"`: the calendar shows no
  appointments in it and does not offer it for a new appointment (`forEvents` in
  `web/src/agenda/api.ts`). The plugin creates the default list "Taken" (slug `taken`) itself; a
  calendar with appointments that also holds tasks (e.g. "Persoonlijk") is shown by Tasks too, but
  cannot be removed there.
- A **task** is a VTODO (`app/taken/vtodo.py`): SUMMARY, DESCRIPTION, STATUS/COMPLETED, PRIORITY
  (star = 1, like Tasks.org), DUE (day, or day and time from another app), RRULE, CATEGORIES,
  X-APPLE-SORT-ORDER (own order), VALARM (reminder), ATTACH (attachments) and X-PLATFORM-ASSIGNEE
  (assigned). A change only rewrites what Tasks manages; the rest (own fields of other apps)
  stays. A **step** is a VTODO with RELATED-TO to the task, like subtasks in Tasks.org.
- **My Day**, groups, the sorting and the settings are per user: setting `taken:<user>` (no
  migration). A new day empties My Day and keeps the previous one for the suggestions.
- **Reminders**: task `app.taken.herinneringen:loop` (every minute, in the cluster on one node via
  `app.singleton`); `reminded_for` on the object keeps it to one notification per moment.
  Notification kind `reminder` (the same as for appointments), assigning kind `todo`.
- **Attachments** go into the Files of whoever adds them, folder `Taken/<list>`; the task refers to
  it with `ATTACH:urn:uuid:<node>`. Whoever sees the list can open them via the task. Removing at
  the task leaves the file.
- Everything goes the same way as CalDAV (`caldav.store_object`): the same permissions (read or
  edit), etags and sync.

## Importing from Microsoft To Do

Tasks → Import:

- **Directly**: sign in to Microsoft with a code (device code, `Tasks.Read`, read only). The
  platform fetches all lists, tasks, steps (checklist), notes, due dates, reminders, recurrences,
  categories, importance, completed (with date), links and attachments (up to 25 MB per
  attachment) via Microsoft Graph. The token is not stored. By default with the public app
  "Microsoft Graph Command Line Tools"; if you want your own app registration, set the client id
  at Admin → Plugins → Tasks (personal accounts, public client flows on, permission Tasks.Read).
  To Do's list "Tasks" goes into the list Taken.
- **File**: JSON (what Graph Explorer gives for `/me/todo/lists` or the tasks of a list, or an
  export of Tasks), CSV (e.g. from Excel; columns such as Title, List, Due date, Reminder,
  Important, Completed, Repeat, Categories, Steps separated by `|`, Note; Dutch names too) or
  iCalendar (.ics with VTODOs).
- Importing again duplicates nothing: every task gets a fixed UID (`import-` + hash of the
  source), so a second time updates it.

## API

`api/app/routers/taken.py` (the overview of all routes at the top). The web app is in
`web/src/taken/` (page, detail pane, dialogs, `model.ts` with the logic without DOM).

## Testing

- `api/tests/test_taken.py`: reading and writing VTODO, lists and My Day, steps, recurrence,
  order, reminders (once), sharing and assigning, read only, suggestions, preferences, export,
  importing (JSON, CSV, iCalendar, Microsoft with a fake Graph), attachments.
- `web/src/taken/model.test.ts`: addresses, sorting, Planned, dates, recurrences.
- `e2e/test_taken_web.py`: My Day, step, due date, repeat, star, completing (next time), own list,
  importing from CSV.

## Deliberately not

- No two-way sync with Microsoft: importing is one-off (or again, without duplicates). After that
  the platform is the source; To Do can go.
- No flagged e-mails from Outlook and no tasks from Planner (those are not in To Do itself).
- No themes or backgrounds per list (a colour is possible); no "Added to My Day" as sorting (the
  order of My Day is the own order).
