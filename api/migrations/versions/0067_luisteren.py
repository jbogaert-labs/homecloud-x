"""media_listen en listenbrainz_link: luisterstatistieken, slimme afspeellijsten en
scrobbelen naar ListenBrainz (18-12)

Revision ID: 0067
Revises: 0066
Create Date: 2026-12-18 15:00:00.000000

Twee nieuwe tabellen; niets bestaands verandert. media_listen: één rij per keer dat iemand een
nummer echt beluisterde (app/media/listens.py). listenbrainz_link: het (versleutelde) token per
gebruiker. De downgrade haalt beide weer weg.

Keten: ... -> 0065 (boeken lezen) -> 0066 (overdracht extra) -> 0067 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0067"
down_revision = "0066"
branch_labels = None
depends_on = None

BIGINT_PG = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "media_listen",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("profile", sa.String(36), nullable=False, server_default=""),
        sa.Column(
            "node_id", sa.Uuid(), sa.ForeignKey("node.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("listened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("played_ms", BIGINT_PG, nullable=False, server_default="0"),
        sa.Column("lb", sa.String(8), nullable=True),
    )
    op.create_index("ix_media_listen_user", "media_listen", ["user_id", "profile", "listened_at"])
    op.create_index(
        "ix_media_listen_node", "media_listen", ["user_id", "profile", "node_id", "listened_at"]
    )
    op.create_index("ix_media_listen_lb", "media_listen", ["user_id", "lb", "listened_at"])
    op.create_table(
        "listenbrainz_link",
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("token", sa.JSON(), nullable=False),
        sa.Column("username", sa.String(255), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("error", sa.String(32), nullable=True),
        sa.Column("sent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("listenbrainz_link")
    op.drop_index("ix_media_listen_lb", table_name="media_listen")
    op.drop_index("ix_media_listen_node", table_name="media_listen")
    op.drop_index("ix_media_listen_user", table_name="media_listen")
    op.drop_table("media_listen")
