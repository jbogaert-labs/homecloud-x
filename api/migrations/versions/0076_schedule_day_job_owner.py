"""Recurring budget transactions keep their day of the month; jobs get an owner; failed virus
scans are retried

Revision ID: 0076
Revises: 0075
Create Date: 2026-12-22 23:00:00.000000

A monthly schedule on the 29th, 30th or 31st moved to the 28th after February and stayed there:
each next date was computed from the previous one. budget_schedule.day_of_month keeps the day
the series falls on; the next date is that day, or the last day of a shorter month. Existing
rows take the day of their next date.

job.owner and job.beat_at: the app process that runs a job and its last heartbeat. On start, a
process only puts back running jobs of its own node, of before this column, or without a recent
heartbeat; a job of another live process (two app processes on one database during a fail-over)
keeps running.

virus_result.attempts and virus_result.retry_at: a scan that failed ("fout") is tried again
later, with a growing wait, instead of never. Rows that failed before this revision are due
right away.

Chain: ... -> 0073 (fk_indexes) -> 0074 (unique_live_name) -> 0075 (user_usage) -> 0076 (this one).
"""

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0076"
down_revision = "0075"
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
    with op.batch_alter_table("job") as batch:
        batch.add_column(sa.Column("owner", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("beat_at", sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table("virus_result") as batch:
        batch.add_column(sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("retry_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_virus_result_retry_at", "virus_result", ["retry_at"])
    virus = sa.table(
        "virus_result", sa.column("status"), sa.column("retry_at", sa.DateTime(timezone=True))
    )
    op.execute(virus.update().where(virus.c.status == "fout").values(retry_at=datetime.now(UTC)))


def downgrade() -> None:
    op.drop_index("ix_virus_result_retry_at", table_name="virus_result")
    with op.batch_alter_table("virus_result") as batch:
        batch.drop_column("retry_at")
        batch.drop_column("attempts")
    with op.batch_alter_table("job") as batch:
        batch.drop_column("beat_at")
        batch.drop_column("owner")
    with op.batch_alter_table("budget_schedule") as batch:
        batch.drop_column("day_of_month")
