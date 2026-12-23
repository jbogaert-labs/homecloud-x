"""website changes: browser, price and stock, conditions (plugin websites)

Revision ID: 0076
Revises: 0075
Create Date: 2026-12-22 15:00:00.000000

docs/websites.md: a followed website can be a product page (kind), be opened in the page browser,
send its own headers and steps (private, encrypted) and only notify under conditions (rules).
A version keeps the price and stock it found (facts) and a picture of the page (shot).
Only new columns with a default: existing websites keep working as they did.

Chain: ... -> 0074 (unique_live_name) -> 0075 (user_usage) -> 0076 (this one).
"""

import sqlalchemy as sa
from alembic import op

revision = "0076"
down_revision = "0075"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "web_watch", sa.Column("kind", sa.String(10), nullable=False, server_default="text")
    )
    op.add_column(
        "web_watch", sa.Column("browser", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.add_column("web_watch", sa.Column("private", sa.JSON(), nullable=True))
    op.add_column("web_watch", sa.Column("rules", sa.JSON(), nullable=True))
    op.add_column("web_watch", sa.Column("facts", sa.JSON(), nullable=True))
    op.add_column("web_snapshot", sa.Column("facts", sa.JSON(), nullable=True))
    op.add_column("web_snapshot", sa.Column("shot", sa.LargeBinary(), nullable=True))


def downgrade() -> None:
    op.drop_column("web_snapshot", "shot")
    op.drop_column("web_snapshot", "facts")
    for name in ("facts", "rules", "private", "browser", "kind"):
        op.drop_column("web_watch", name)
