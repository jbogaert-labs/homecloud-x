"""home sharing: home_share (plugins thuis-voertuigen and thuis-planten)

Revision ID: 0077
Revises: 0076
Create Date: 2026-12-22 20:00:00.000000

docs/thuis.md, "Sharing": a vehicle or plant shared with a user or a group, to look at or to keep
up together. file_share_id is the share of its folder in Files that came with it, so that one goes
away again with the sharing. Only a new table: existing data does not change.

Chain: ... -> 0075 (user_usage) -> 0076 (website changes) -> 0077 (this one).
"""

import sqlalchemy as sa
from alembic import op

revision = "0077"
down_revision = "0076"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "home_share",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "item_id",
            sa.Uuid(),
            sa.ForeignKey("home_item.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "grantee_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=True
        ),
        sa.Column(
            "group_id", sa.Uuid(), sa.ForeignKey("user_group.id", ondelete="CASCADE"), nullable=True
        ),
        sa.Column(
            "file_share_id",
            sa.Uuid(),
            sa.ForeignKey("share.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("permission", sa.String(8), nullable=False, server_default="read"),
        sa.Column("notify", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("item_id", "grantee_id", name="uq_home_share_user"),
        sa.UniqueConstraint("item_id", "group_id", name="uq_home_share_group"),
        sa.CheckConstraint("permission IN ('read', 'write')", name="ck_home_share_permission"),
        sa.CheckConstraint(
            "(grantee_id IS NULL) <> (group_id IS NULL)", name="ck_home_share_one_target"
        ),
    )
    op.create_index("ix_home_share_item_id", "home_share", ["item_id"])
    op.create_index("ix_home_share_grantee_id", "home_share", ["grantee_id"])
    op.create_index("ix_home_share_group_id", "home_share", ["group_id"])
    op.create_index("ix_home_share_file_share_id", "home_share", ["file_share_id"])


def downgrade() -> None:
    op.drop_table("home_share")
