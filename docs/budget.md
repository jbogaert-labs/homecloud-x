# Budget (plugin `budget`)

As of 7-12-2026. Request from Jonas: replace Actual Budget ("keep a budget planner"), with at
least everything Actual does and with importing his existing budget, so Actual can go.

## What it does

- **Budget** in the main menu (group Home), not for guests. Several budgets per user; a budget can
  be shared with other users of the platform (Settings → Collaborate: they may do everything
  except delete and choose who collaborates).
- **Month**: the envelope budget as in Actual. Per category what you budget, what went out
  (click: the transactions) and the balance; per group the totals; at the top **To budget** with
  the breakdown (left over from last month, income, overspent last month, budgeted, held).
  - You type amounts in the cell; arithmetic is allowed ("100+25").
  - **Fill in**: like last month, what was spent last month, average of 3 months, according to
    the goals, or everything to 0.
  - **Move money** between envelopes or from/to To budget.
  - **Hold for next month** (Actual: "hold for next month").
  - Per category: name, group, hide, **carry overspending** (Actual: "rollover overspending"), a
    **goal** (an amount every month, or an amount by a month) and notes. Deleting is possible with
    "transactions and budget go to" another category.
- **Accounts**: on budget (every expense gets a category) and off budget (savings, investments,
  loan: only the balance counts), close, notes.
  - Transactions with payee, category, notes, cleared; **split** over categories; **transfers**
    between accounts (two halves that change together; between two on-budget accounts without
    category, to off budget with one).
  - Search, "Uncategorised", running balance per account, give several a category at once, clear
    or delete.
  - **Reconcile** with the bank: the balance according to the bank; what is cleared gets locked
    (reconciled), a difference becomes an adjustment.
  - **Import bank file**: CSV (columns are guessed on common Dutch, French and English names,
    tested with a KBC export; otherwise you choose them yourself), OFX/QFX, QIF and CAMT.053. Every
    line gets a fixed key: importing again gives no duplicates.
- **Rules**: if payee/memo is/contains/starts with, or amount is/greater/smaller, then category,
  payee or memo. The last rule that matches wins. Next to that every payee remembers the category
  it got last time. "Apply to uncategorised transactions" does it afterwards.
- **Payees** (Settings): rename, merge, fixed category.
- **Scheduled transactions**: rent, salary, subscriptions; every day/week/month/year (or every so
  many). They show as "scheduled" in the month and under Upcoming. With **automatic** the server
  books them on the day itself, otherwise with Book now; Skip moves on once. **Fixed costs from
  Home** (plugin `thuis-kosten`) can be taken over as scheduled transactions in one go.
- **Reports**: net worth per month (assets and debts), income and expenses per month, and
  expenses and income per category, over 6/12/24 months, this or last year. Every chart also as a
  table.
- **Export**: all transactions as CSV (semicolon, Excel friendly).

## Importing from Actual

In Actual: **Settings → Export** gives a zip with `db.sqlite` and `metadata.json`. In the
platform: Budget → New budget → Import from Actual (or Settings → Import another budget). It
becomes a new budget; existing budgets stay.

What comes along: accounts (on/off budget, closed), groups and categories (also merged ones, via
`category_mapping`), payees (via `payee_mapping`), all transactions with splits, transfers,
cleared/reconciled and notes, the amounts per month (`zero_budgets`), carry overspending (the
`carryover` of the last month), held per month (`zero_budget_months.buffered`), simple rules and
scheduled transactions (one date with an interval). What does not come along: rules with
conditions or actions that do not exist here and scheduled transactions with a complicated
pattern (the counter is in the answer: `rules_skipped`, `schedules_skipped`), and the deleted rows
(`tombstone`). Read with the standard library (`sqlite3`, read only); the zip may be at most
300 MB.

## How

- Amounts in **cents** (integers), expenses negative, like Actual.
- Tables (**migration 0051**): `budget_book`, `budget_account`, `budget_group`, `budget_category`,
  `budget_payee`, `budget_tx` (with `parent_id` for splits, `transfer_id` for the other half,
  `imported_id` against double imports), `budget_month` (budgeted per category per month),
  `budget_rule`, `budget_schedule`. Everything goes with the book (CASCADE); off or removed: the
  tables and data stay.
- `app/budget/calc.py` computes the months, from the first month with data to the requested one
  (at most 600): balance = carried from last month + budgeted + activity; a positive balance
  always carries over, a negative one only with "carry overspending", otherwise it is taken off To
  budget of the next month.
- `app/budget/imports.py` (CSV/OFX/QIF/CAMT), `app/budget/actual.py` (Actual zip),
  `app/budget/schedules.py` (scheduled transactions; the task `app.budget.schedules:loop` checks
  every 15 minutes; in the cluster one node claims a scheduled transaction with a conditional
  UPDATE), `app/budget/reports.py`, `app/routers/budget.py` (the routes are at the top of that
  file).
- Web: `web/src/budget/` (lazy chunk, dictionary `budget`). The first load only grows with the
  route and the menu item (budget 108.1 KB).

## Deliberately not

- **Bank link** (Actual: GoCardless/SimpleFIN): needs an account at a third party and GoCardless
  no longer accepts new users; importing a bank file works with every bank.
- **Tracking budget** (Actual's second budget type, without To budget): not as a separate type. A
  tracking budget from Actual arrives as an envelope budget, with the same amounts per month
  (`reflect_budgets`); the reports show income and expenses as there.
- Importing from YNAB: only Actual was asked (Actual itself can read YNAB and export again).
