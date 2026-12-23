"""downloader: archive passwords and "start now" per package (plugin downloader)

Revision ID: 0079
Revises: 0078
Create Date: 2026-12-22 23:00:00.000000

docs/downloader.md: the passwords to try on the archives of a package (sealed with the app secret),
and packages that do not wait for the download hours. Only new columns: existing data does not
change.

Chain: ... -> 0077 (home_share) -> 0078 (extern_transfer) -> 0079 (this one).
"""

import sqlalchemy as sa
from alembic import op

revision = "0079"
down_revision = "0078"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("dl_package", sa.Column("passwords", sa.Text(), nullable=True))
    op.add_column(
        "dl_package",
        sa.Column("start_now", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("dl_package", "start_now")
    op.drop_column("dl_package", "passwords")
