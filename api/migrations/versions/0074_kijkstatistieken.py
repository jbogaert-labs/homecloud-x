"""watch statistics: play_log (plugin kijkstatistieken)

Revision ID: 0074
Revises: 0073
Create Date: 2026-12-22 10:30:00.000000

docs/kijkstatistieken.md: one row per time someone played something, with the device and how it
was played. The title is copied, so the history stays when a file is deleted (node_id is then
empty). Only a new table: existing data does not change.

Chain: ... -> 0072 (nas_map_read_only) -> 0073 (fk_indexes) -> 0074 (this one).
"""

import sqlalchemy as sa
from alembic import op

revision = "0074"
down_revision = "0073"
branch_labels = None
depends_on = None

TIME = sa.DateTime(timezone=True)
BIG = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "play_log",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("profile", sa.String(36), nullable=False, server_default=""),
        sa.Column(
            "node_id", sa.Uuid(), sa.ForeignKey("node.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("kind", sa.String(16), nullable=False, server_default=""),
        sa.Column("title", sa.String(500), nullable=False, server_default=""),
        sa.Column("show", sa.String(500), nullable=False, server_default=""),
        sa.Column("started_at", TIME, nullable=False),
        sa.Column("ended_at", TIME, nullable=False),
        sa.Column("played_ms", BIG, nullable=False, server_default="0"),
        sa.Column("position_ms", BIG, nullable=False, server_default="0"),
        sa.Column("duration_ms", BIG, nullable=False, server_default="0"),
        sa.Column("watched", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("mode", sa.String(16), nullable=False, server_default=""),
        sa.Column("reasons", sa.String(200), nullable=False, server_default=""),
        sa.Column("source", sa.String(120), nullable=False, server_default=""),
        sa.Column("client", sa.String(80), nullable=False, server_default=""),
        sa.Column("ip", sa.String(64), nullable=False, server_default=""),
        sa.Column("public", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("told", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_play_log_started", "play_log", ["started_at"])
    op.create_index("ix_play_log_user", "play_log", ["user_id", "started_at"])
    op.create_index("ix_play_log_node_id", "play_log", ["node_id"])


def downgrade() -> None:
    op.drop_table("play_log")
