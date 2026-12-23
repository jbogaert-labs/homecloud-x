"""sync: encrypted sharing per device and bandwidth limits per device (plugin sync)

Revision ID: 0079
Revises: 0078
Create Date: 2026-12-23 00:30:00.000000

docs/synchroniseren.md: the password per device of a folder that is shared encrypted (sealed with
the app secret), and how fast a device may receive and send. Only new columns: existing data does
not change.

Chain: ... -> 0077 (extern_transfer) -> 0078 (dl_package) -> 0079 (this one).
"""

import sqlalchemy as sa
from alembic import op

revision = "0079"
down_revision = "0078"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sync_folder") as batch:
        batch.add_column(sa.Column("passwords", sa.JSON(), nullable=True))
    with op.batch_alter_table("sync_device") as batch:
        for name in ("send_kib", "recv_kib"):
            batch.add_column(sa.Column(name, sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("sync_device") as batch:
        batch.drop_column("recv_kib")
        batch.drop_column("send_kib")
    with op.batch_alter_table("sync_folder") as batch:
        batch.drop_column("passwords")
