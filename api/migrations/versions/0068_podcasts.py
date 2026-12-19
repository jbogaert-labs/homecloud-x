"""podcasts: abonnementen via RSS, afleveringen en waar je stopte (plugin podcasts, 18-12)

Revision ID: 0068
Revises: 0067
Create Date: 2026-12-18 15:00:00.000000

Twee nieuwe tabellen (docs/podcasts.md): podcast_feed (een abonnement van één gebruiker, met
automatisch downloaden) en podcast_episode (een aflevering, of hij op de server staat, en waar
je stopte). De downgrade haalt ze weg, met alles wat erin staat; de bestanden in
data_dir/podcasts blijven staan.

Keten: ... -> 0065 (boeken lezen) -> 0066 (overdracht: meer) -> 0067 (luisteren) -> 0068 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0068"
down_revision = "0067"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "podcast_feed",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("url", sa.String(2000), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("author", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("image", sa.String(2000), nullable=False),
        sa.Column("link", sa.String(2000), nullable=False),
        sa.Column("auto_download", sa.Boolean(), nullable=False),
        sa.Column("keep", sa.Integer(), nullable=False),
        sa.Column("etag", sa.String(300), nullable=True),
        sa.Column("modified", sa.String(100), nullable=True),
        sa.Column("refreshed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("refresh_error", sa.String(300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("owner_id", "url", name="uq_podcast_feed_owner_url"),
    )
    op.create_index("ix_podcast_feed_owner_id", "podcast_feed", ["owner_id"])
    op.create_table(
        "podcast_episode",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "feed_id",
            sa.Uuid(),
            sa.ForeignKey("podcast_feed.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("guid", sa.String(500), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("audio_url", sa.String(2000), nullable=False),
        sa.Column("mime", sa.String(100), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=True),
        sa.Column("duration_s", sa.Integer(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("image", sa.String(2000), nullable=False),
        sa.Column("file", sa.String(300), nullable=True),
        sa.Column("file_size", sa.BigInteger(), nullable=True),
        sa.Column("downloaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("download_error", sa.String(300), nullable=True),
        sa.Column("pinned", sa.Boolean(), nullable=False),
        sa.Column("position_s", sa.Integer(), nullable=False),
        sa.Column("played", sa.Boolean(), nullable=False),
        sa.Column("listened_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("feed_id", "guid", name="uq_podcast_episode_guid"),
    )
    op.create_index(
        "ix_podcast_episode_feed_published", "podcast_episode", ["feed_id", "published_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_podcast_episode_feed_published", table_name="podcast_episode")
    op.drop_table("podcast_episode")
    op.drop_index("ix_podcast_feed_owner_id", table_name="podcast_feed")
    op.drop_table("podcast_feed")
