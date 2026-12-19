"""photo_info en blob_color: titel, omschrijving, archief, datum met de hand en kleur (PhotoPrism)

Revision ID: 0071
Revises: 0070
Create Date: 2026-12-19 06:00:00.000000

Twee nieuwe tabellen, op SQLite en PostgreSQL gelijk: per foto of video wat de eigenaar er zelf
bij zette (titel, omschrijving, gearchiveerd, opnamedatum met de hand), en per afbeelding de
hoofdkleur uit de thumbnail (blob_color, gevuld door app/photo_color.py). Niets aan bestaande
tabellen. De downgrade haalt ze weg.

Keten: ... -> 0069 (telefoon) -> 0070 (media_plex, PR 12) -> 0071 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0071"
down_revision = "0070"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "photo_info",
        sa.Column(
            "node_id",
            sa.Uuid(),
            sa.ForeignKey("node.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "owner_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("caption", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("date_set", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_photo_info_owner_archived", "photo_info", ["owner_id", "archived_at"])

    op.create_table(
        "blob_color",
        sa.Column(
            "blob_sha",
            sa.String(64),
            sa.ForeignKey("blob.sha256", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("color", sa.String(16), nullable=True),
        sa.Column("mono", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_blob_color_color", "blob_color", ["color"])


def downgrade() -> None:
    op.drop_index("ix_blob_color_color", table_name="blob_color")
    op.drop_table("blob_color")
    op.drop_index("ix_photo_info_owner_archived", table_name="photo_info")
    op.drop_table("photo_info")
