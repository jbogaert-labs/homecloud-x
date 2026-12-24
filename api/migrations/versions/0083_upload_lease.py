"""A lease on a running upload, for several active nodes

Revision ID: 0083
Revises: 0082
Create Date: 2026-12-23 12:00:00.000000

upload.lease (a token) and upload.lease_until: which request is busy with this upload, and until
when that counts (app/uploadlease.py). Both stay empty on SQLite, where one process does all.

Chain: ... -> 0081 (db_upkeep) -> 0082 (kijkstatistieken) -> 0083 (this one).
"""

import sqlalchemy as sa
from alembic import op

revision = "0083"
down_revision = "0082"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("upload", sa.Column("lease", sa.Uuid(), nullable=True))
    op.add_column("upload", sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("upload", "lease_until")
    op.drop_column("upload", "lease")
