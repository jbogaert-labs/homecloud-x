"""phone_link: Telefoon koppelen (plugin telefoon, zoals KDE Connect)

Revision ID: 0069
Revises: 0068
Create Date: 2026-12-18 20:00:00.000000

Eén nieuwe tabel, op SQLite en PostgreSQL gelijk: de gekoppelde telefoons van een gebruiker (met
de sha256 van hun eigen sleutel). Meldingen, de afstandsbediening en de opdrachten aan de telefoon
staan niet in de database. Niets aan bestaande tabellen. De downgrade haalt de tabel weg.

Keten: ... -> 0066 (overdracht) -> 0067 (luisteren) -> 0068 (podcasts) -> 0069 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0069"
down_revision = "0068"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "phone_link",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("install_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("os", sa.String(40), nullable=False),
        sa.Column("app_version", sa.String(20), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("battery", sa.Integer(), nullable=True),
        sa.Column("charging", sa.Boolean(), nullable=True),
        sa.Column("network", sa.String(20), nullable=False),
        sa.Column("notifications", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("user_id", "install_id", name="uq_phone_link_install"),
        sa.UniqueConstraint("token_hash", name="uq_phone_link_token"),
    )
    op.create_index("ix_phone_link_user_id", "phone_link", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_phone_link_user_id", table_name="phone_link")
    op.drop_table("phone_link")
