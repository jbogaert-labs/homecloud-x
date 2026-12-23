"""transfer queue of External storage: extern_transfer (plugin extern)

Revision ID: 0078
Revises: 0077
Create Date: 2026-12-22 22:00:00.000000

docs/externe-opslag.md, "Transfer queue": every file or folder that goes to or comes from a server,
with how far it got, so it continues after an interruption or a restart. Only a new table: existing
data does not change.

Chain: ... -> 0076 (website changes) -> 0077 (home_share) -> 0078 (this one).
"""

import sqlalchemy as sa
from alembic import op

revision = "0078"
down_revision = "0077"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "extern_transfer",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("connection_id", sa.String(64), nullable=False),
        sa.Column("batch", sa.Uuid(), nullable=False),
        sa.Column("direction", sa.String(4), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("is_dir", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "node_id", sa.Uuid(), sa.ForeignKey("node.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column(
            "folder_id", sa.Uuid(), sa.ForeignKey("node.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("staged", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("depth", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("on_exists", sa.String(12), nullable=False, server_default="overwrite"),
        sa.Column("state", sa.String(12), nullable=False, server_default="waiting"),
        sa.Column("size", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("done", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("source_tag", sa.String(200), nullable=True),
        sa.Column("target_tag", sa.String(200), nullable=True),
        sa.Column("error", sa.String(40), nullable=True),
        sa.Column("tries", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("direction IN ('up', 'down')", name="ck_extern_transfer_direction"),
    )
    op.create_index("ix_extern_transfer_user_id", "extern_transfer", ["user_id"])
    op.create_index("ix_extern_transfer_node_id", "extern_transfer", ["node_id"])
    op.create_index("ix_extern_transfer_folder_id", "extern_transfer", ["folder_id"])
    op.create_index("ix_extern_transfer_state", "extern_transfer", ["state", "created_at"])


def downgrade() -> None:
    op.drop_table("extern_transfer")
