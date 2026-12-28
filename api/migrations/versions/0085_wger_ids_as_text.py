"""The wger ids the import remembers become text, for wger 2.6 and later

Revision ID: 0085
Revises: 0084
Create Date: 2026-12-28 15:00:00.000000

Since wger 2.6 the ids of measurement categories, measurements, nutrition plans, meals, meal
items and diary entries are UUID strings instead of integers. The import remembers the wger id
of what it took over, so that importing again creates no duplicates. Those columns were
integers, and the import skipped every row with another kind of id: no body measurements and
no nutrition at all from wger 2.6 and later.

Every remembered wger id is text now (workout_session.wger_id already was): workout_exercise,
workout_routine, workout_measure_cat, workout_photo, food_plan and food_log. Existing values
keep their digits ("12"), so importing again still recognises them.

SQLite: no batch (a copy of the table). Dropping the old table deletes its rows first, and with
foreign keys on that also deletes the rows that point to them (the items of a routine, the
values of a measurement, the meals of a plan). A new column, a copy of the values and a rename
(ALTER TABLE DROP COLUMN, SQLite ≥ 3.35, as in 0010) keep every row in place.

Going back makes the columns integers again. An id that is not a number (taken over from wger
2.6 or later) becomes NULL: importing again after that adds those rows a second time.

Chain: ... -> 0083 (upload_lease) -> 0084 (schedule_day_job_owner) -> 0085 (this one).
"""

import sqlalchemy as sa
from alembic import op

revision = "0085"
down_revision = "0084"
branch_labels = None
depends_on = None

TABLES = (
    "workout_exercise",
    "workout_routine",
    "workout_measure_cat",
    "workout_photo",
    "food_plan",
    "food_log",
)


def upgrade() -> None:
    sqlite = op.get_bind().dialect.name == "sqlite"
    for table in TABLES:
        if sqlite:
            op.execute(f"ALTER TABLE {table} ADD COLUMN wger_text VARCHAR(60)")
            op.execute(f"UPDATE {table} SET wger_text = CAST(wger_id AS TEXT)")
            op.execute(f"ALTER TABLE {table} DROP COLUMN wger_id")
            op.execute(f"ALTER TABLE {table} RENAME COLUMN wger_text TO wger_id")
        else:
            op.alter_column(
                table,
                "wger_id",
                existing_type=sa.Integer(),
                type_=sa.String(length=60),
                existing_nullable=True,
                postgresql_using="wger_id::text",
            )


def downgrade() -> None:
    sqlite = op.get_bind().dialect.name == "sqlite"
    for table in TABLES:
        if sqlite:
            # Up to nine digits: what fits in the integer of PostgreSQL, the same on both
            number = (
                "wger_id IS NOT NULL AND wger_id <> '' AND wger_id NOT GLOB '*[^0-9]*' "
                "AND length(wger_id) <= 9"
            )
            op.execute(f"ALTER TABLE {table} ADD COLUMN wger_number INTEGER")
            op.execute(f"UPDATE {table} SET wger_number = CAST(wger_id AS INTEGER) WHERE {number}")
            op.execute(f"ALTER TABLE {table} DROP COLUMN wger_id")
            op.execute(f"ALTER TABLE {table} RENAME COLUMN wger_number TO wger_id")
        else:
            op.alter_column(
                table,
                "wger_id",
                existing_type=sa.String(length=60),
                type_=sa.Integer(),
                existing_nullable=True,
                postgresql_using=("CASE WHEN wger_id ~ '^[0-9]{1,9}$' THEN wger_id::integer END"),
            )
