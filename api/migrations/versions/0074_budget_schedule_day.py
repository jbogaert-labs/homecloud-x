"""Recurring budget transactions keep their day of the month

Revision ID: 0074
Revises: 0073
Create Date: 2026-12-22 23:00:00.000000

A monthly schedule on the 29th, 30th or 31st moved to the 28th after February and stayed there:
each next date was computed from the previous one. budget_schedule.day_of_month keeps the day
the series falls on; the next date is that day, or the last day of a shorter month. Existing
rows take the day of their next date.

Chain: ... -> 0072 (nas_map_read_only) -> 0073 (fk_indexes) -> 0074 (this one).
"""

import sqlalchemy as sa
from alembic import op

revision = "0074"
down_revision = "0073"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("budget_schedule") as batch:
        batch.add_column(sa.Column("day_of_month", sa.Integer(), nullable=True))
    day = (
        "CAST(strftime('%d', next_date) AS INTEGER)"
        if op.get_bind().dialect.name == "sqlite"
        else "CAST(EXTRACT(DAY FROM next_date) AS INTEGER)"
    )
    op.execute(f"UPDATE budget_schedule SET day_of_month = {day}")


def downgrade() -> None:
    with op.batch_alter_table("budget_schedule") as batch:
        batch.drop_column("day_of_month")
