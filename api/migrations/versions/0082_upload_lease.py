"""A lease on a running upload, for several active nodes

Revision ID: 0082
Revises: 0074
Create Date: 2026-12-23 12:00:00.000000

upload.lease (a token) and upload.lease_until: which request is busy with this upload, and until
when that counts (app/uploadlease.py). Both stay empty on SQLite, where one process does all.

Revisions 0075 to 0081 belong to other open pull requests. Whichever merges last points its
down_revision at the head of that moment.
"""

import sqlalchemy as sa
from alembic import op

revision = "0082"
down_revision = "0074"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("upload", sa.Column("lease", sa.Uuid(), nullable=True))
    op.add_column("upload", sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("upload", "lease_until")
    op.drop_column("upload", "lease")
