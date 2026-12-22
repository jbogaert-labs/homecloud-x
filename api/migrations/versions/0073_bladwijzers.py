"""bookmarks: bookmark_folder, bookmark_member and bookmark (plugin bladwijzers)

Revision ID: 0073
Revises: 0072
Create Date: 2026-12-22 09:30:00.000000

docs/bladwijzers.md: the replacement for Linkwarden. A bookmark belongs to one user and is in at
most one folder; a folder can be in another folder, be shared with other users
(bookmark_member) and have a public read-only link (public_token). `text` and `blocks` are the
saved copy of the page. Only new tables: existing data does not change.

Chain: ... -> 0071 (photo_info) -> 0072 (nas_map_read_only) -> 0073 (this one).
"""

import sqlalchemy as sa
from alembic import op

revision = "0073"
down_revision = "0072"
branch_labels = None
depends_on = None

TIME = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "bookmark_folder",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "parent_id",
            sa.Uuid(),
            sa.ForeignKey("bookmark_folder.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("color", sa.String(7), nullable=False, server_default=""),
        sa.Column("public_token", sa.String(64), nullable=True),
        sa.Column("created_at", TIME, nullable=False),
    )
    op.create_index("ix_bookmark_folder_owner_id", "bookmark_folder", ["owner_id"])
    op.create_index("ix_bookmark_folder_parent_id", "bookmark_folder", ["parent_id"])
    op.create_index("ix_bookmark_folder_token", "bookmark_folder", ["public_token"], unique=True)
    op.create_table(
        "bookmark_member",
        sa.Column(
            "folder_id",
            sa.Uuid(),
            sa.ForeignKey("bookmark_folder.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("can_edit", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_bookmark_member_user_id", "bookmark_member", ["user_id"])
    op.create_table(
        "bookmark",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "folder_id",
            sa.Uuid(),
            sa.ForeignKey("bookmark_folder.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "added_by", sa.Uuid(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("url", sa.String(2000), nullable=False),
        sa.Column("url_key", sa.String(64), nullable=False),
        sa.Column("title", sa.String(300), nullable=False, server_default=""),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("tags", sa.Text(), nullable=False, server_default=""),
        sa.Column("pinned", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("text", sa.Text(), nullable=False, server_default=""),
        sa.Column("blocks", sa.JSON(), nullable=True),
        sa.Column("saved_at", TIME, nullable=True),
        sa.Column("checked_at", TIME, nullable=True),
        sa.Column("next_check_at", TIME, nullable=True),
        sa.Column("error", sa.String(40), nullable=True),
        sa.Column("created_at", TIME, nullable=False),
        sa.Column("updated_at", TIME, nullable=False),
    )
    op.create_index("ix_bookmark_owner_created", "bookmark", ["owner_id", "created_at"])
    op.create_index("ix_bookmark_owner_key", "bookmark", ["owner_id", "url_key"])
    op.create_index("ix_bookmark_folder", "bookmark", ["folder_id"])
    op.create_index("ix_bookmark_next", "bookmark", ["next_check_at"])


def downgrade() -> None:
    op.drop_table("bookmark")
    op.drop_table("bookmark_member")
    op.drop_table("bookmark_folder")
