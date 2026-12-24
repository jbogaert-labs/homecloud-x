"""sync: encrypted sharing per device and bandwidth limits per device (plugin sync)

Revision ID: 0080
Revises: 0079
Create Date: 2026-12-23 00:30:00.000000

docs/synchroniseren.md: the password per device of a folder that is shared encrypted (sealed with
the app secret), and how fast a device may receive and send. Only new columns: existing data does
not change.

Chain: ... -> 0078 (extern_transfer) -> 0079 (dl_package) -> 0080 (this one).
"""

import sqlalchemy as sa
from alembic import op

revision = "0080"
down_revision = "0079"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # No batch: that reflects `node` as well (folder_id) and warns about its expression index
    op.add_column("sync_folder", sa.Column("passwords", sa.JSON(), nullable=True))
    for name in ("send_kib", "recv_kib"):
        op.add_column(
            "sync_device", sa.Column(name, sa.Integer(), nullable=False, server_default="0")
        )


def downgrade() -> None:
    op.drop_column("sync_device", "recv_kib")
    op.drop_column("sync_device", "send_kib")
    op.drop_column("sync_folder", "passwords")
