"""media zoals Plex: genres, score en makers bij media_facts, en Op mijn lijst (19-12)

Revision ID: 0070
Revises: 0069
Create Date: 2026-12-19 06:00:00.000000

- media_facts krijgt genres (JSON, NULL = van voor deze migratie: de ronde van app/arr/facts.py
  haalt die opnieuw op), rating (de score van TMDB) en people ([{name, job}]). Daarmee filtert en
  sorteert de lijst van een bibliotheek, en zoekt "Meer zoals dit" (app/media/discover.py).
- media_watchlist: Op mijn lijst, per gebruiker en profiel (een film, video of serie).
- media_rating: sterren op een nummer, album of artiest (muziek, zoals Plexamp).

De downgrade haalt de twee tabellen en de drie kolommen weg.

Keten: ... -> 0067 (luisteren) -> 0068 (podcasts) -> 0069 (telefoon) -> 0070 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0070"
down_revision = "0069"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("media_facts") as batch:
        batch.add_column(sa.Column("genres", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("rating", sa.Float(), nullable=True))
        batch.add_column(sa.Column("people", sa.JSON(), nullable=False, server_default="[]"))
    op.create_table(
        "media_watchlist",
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("profile", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(8), primary_key=True),
        sa.Column("target", sa.Uuid(), primary_key=True),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_media_watchlist_user", "media_watchlist", ["user_id", "profile", "added_at"]
    )
    op.create_table(
        "media_rating",
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("profile", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(8), primary_key=True),
        sa.Column("target", sa.String(255), primary_key=True),
        sa.Column("stars", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_media_rating_user", "media_rating", ["user_id", "profile", "kind", "stars"])


def downgrade() -> None:
    op.drop_index("ix_media_rating_user", table_name="media_rating")
    op.drop_table("media_rating")
    op.drop_index("ix_media_watchlist_user", table_name="media_watchlist")
    op.drop_table("media_watchlist")
    with op.batch_alter_table("media_facts") as batch:
        batch.drop_column("people")
        batch.drop_column("rating")
        batch.drop_column("genres")
