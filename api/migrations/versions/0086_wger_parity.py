"""Workouts and Nutrition: what wger had and the platform did not

Revision ID: 0086
Revises: 0085
Create Date: 2026-12-28 17:00:00.000000

New columns, the same on SQLite and PostgreSQL (existing rows get an empty value):

- workout_routine: is_template, shared (own templates, shared with the other users of this
  server) and day_types (JSON, default {}: EMOM, AMRAP, ... per day);
- workout_routine_item and workout_set: set_type (warm-up, drop set, ...) and weight_unit
  (plates, km/h or mph instead of kg);
- workout_measure_cat: group_name and chart (grouping, and a line or bars);
- food_item: nutriscore, vegan, vegetarian;
- food_plan: goal_units (JSON: a goal as a share of the energy or per kg of body weight).

Several weigh-ins and measurements on one day: body_weight and workout_measure get a column
`time` ("" or "07:30"), and their unique constraint goes from (owner, day) to (owner, day,
time), and from (kind, day) to (kind, day, time). Existing rows keep time "".

SQLite cannot drop a constraint, so those two tables are copied (batch). That is safe for
exactly these two: no other table points to them, so dropping the old table deletes nothing
else (see 0085 for the tables where it would).

Going back removes the columns. Of several weigh-ins or measurements on one day only the last
one stays (the latest time), as it was before.

Chain: ... -> 0084 (schedule_day_job_owner) -> 0085 (wger_ids_as_text) -> 0086 (this one).
"""

import sqlalchemy as sa
from alembic import op

revision = "0086"
down_revision = "0085"
branch_labels = None
depends_on = None

# (table, column, type, default) in the order they are added; going back drops them in reverse.
# A default of None is a column that may be empty.
COLUMNS: tuple[tuple[str, str, sa.types.TypeEngine, object], ...] = (
    ("workout_routine", "is_template", sa.Boolean(), sa.false()),
    ("workout_routine", "shared", sa.Boolean(), sa.false()),
    ("workout_routine", "day_types", sa.JSON(), "{}"),
    ("workout_routine_item", "set_type", sa.String(10), ""),
    ("workout_routine_item", "weight_unit", sa.String(6), ""),
    ("workout_set", "set_type", sa.String(10), ""),
    ("workout_set", "weight_unit", sa.String(6), ""),
    ("workout_measure_cat", "group_name", sa.String(60), ""),
    ("workout_measure_cat", "chart", sa.String(8), ""),
    ("food_item", "nutriscore", sa.String(1), ""),
    ("food_item", "vegan", sa.Boolean(), None),
    ("food_item", "vegetarian", sa.Boolean(), None),
    ("food_plan", "goal_units", sa.JSON(), None),
)
# (table, the column that owns the row, old constraint, new constraint)
PER_DAY = (
    ("body_weight", "owner_id", "uq_body_weight_day", "uq_body_weight_day_time"),
    ("workout_measure", "cat_id", "uq_workout_measure_day", "uq_workout_measure_day_time"),
)


def upgrade() -> None:
    for table, name, kind, default in COLUMNS:
        if default is None:
            op.add_column(table, sa.Column(name, kind, nullable=True))
        else:
            op.add_column(table, sa.Column(name, kind, server_default=default, nullable=False))
    for table, owner, old, new in PER_DAY:
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("time", sa.String(5), server_default="", nullable=False))
            batch.drop_constraint(old, type_="unique")
            batch.create_unique_constraint(new, [owner, "day", "time"])


def downgrade() -> None:
    sqlite = op.get_bind().dialect.name == "sqlite"
    for table, owner, old, new in reversed(PER_DAY):
        # One per day again: the last one of the day stays
        op.execute(
            f"DELETE FROM {table} WHERE id IN (SELECT id FROM (SELECT id, ROW_NUMBER() OVER "
            f'(PARTITION BY {owner}, day ORDER BY "time" DESC) AS n FROM {table}) AS t '
            "WHERE n > 1)"
        )
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(new, type_="unique")
            batch.drop_column("time")
            batch.create_unique_constraint(old, [owner, "day"])
    for table, name, _kind, _default in reversed(COLUMNS):
        if sqlite:
            # ALTER TABLE DROP COLUMN (SQLite ≥ 3.35) keeps every row in place; a batch would
            # copy the table and, with foreign keys on, delete the rows that point to it
            op.execute(f'ALTER TABLE {table} DROP COLUMN "{name}"')
        else:
            op.drop_column(table, name)
