"""nas_map.read_only: a library that reads a folder in place without ever writing to it

Revision ID: 0072
Revises: 0071
Create Date: 2026-12-20 16:00:00.000000

Disk management, phase D9 (docs/disk-management.md): a NAS map can be read-only. Its round only
brings files from the folder into the library (the blobs are symlinks to them) and never writes,
renames or removes anything in the folder, so the folder can be a read-only bind mount (for
example a dataset of the former TrueNAS pool). Existing rows stay two-way (false).

Chain: ... -> 0070 (media_plex) -> 0071 (photo_info) -> 0072 (this one).
"""

import sqlalchemy as sa
from alembic import op

revision = "0072"
down_revision = "0071"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("nas_map") as batch:
        batch.add_column(
            sa.Column("read_only", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("nas_map") as batch:
        batch.drop_column("read_only")
