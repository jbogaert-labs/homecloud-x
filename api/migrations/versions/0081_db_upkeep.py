"""One waiting job per key, indexes for the upkeep, and eleven redundant indexes gone

Revision ID: 0081
Revises: 0074
Create Date: 2026-12-23 10:00:00.000000

- ux_job_key_queued: at most one waiting job per key. The code checked first and inserted after,
  so requests that arrived together queued the same work more than once. Twins that are waiting
  now keep their place but lose their key: no work is dropped.
- ix_refresh_token_expires_at (cleaning up expired logins) and ix_melding_bericht_kanaal_at (the
  latest message per channel, which read the whole table every round).
- dav_collection.pruned_seq: up to where the tombstones of a calendar or address book are gone.
- Eleven indexes that start with the same columns as a wider one: they only cost writes and space.

Revisions 0075 to 0080 belong to another open pull request. Whichever merges last points its
down_revision at the head of that moment.
"""

import sqlalchemy as sa
from alembic import op

revision = "0081"
down_revision = "0074"
branch_labels = None
depends_on = None

REDUNDANT = (
    ("ix_job_status", "job", "status"),
    ("ix_share_node_id", "share", "node_id"),
    ("ix_arr_wanted_library_id", "arr_wanted", "library_id"),
    ("ix_dav_collection_owner_id", "dav_collection", "owner_id"),
    ("ix_dav_share_collection_id", "dav_share", "collection_id"),
    ("ix_sync_device_user_id", "sync_device", "user_id"),
    ("ix_book_author_library", "book_author", "library_id"),
    ("ix_book_library", "book", "library_id"),
    ("ix_find_device_user_id", "find_device", "user_id"),
    ("ix_podcast_feed_owner_id", "podcast_feed", "owner_id"),
    ("ix_phone_link_user_id", "phone_link", "user_id"),
)
WAITING = sa.text("status = 'queued'")


def upgrade() -> None:
    op.execute(
        "UPDATE job SET key = NULL WHERE status = 'queued' AND key IS NOT NULL AND EXISTS ("
        "SELECT 1 FROM job AS twin WHERE twin.key = job.key AND twin.status = 'queued' "
        "AND (twin.created_at < job.created_at "
        "OR (twin.created_at = job.created_at AND twin.id < job.id)))"
    )
    op.create_index(
        "ux_job_key_queued",
        "job",
        ["key"],
        unique=True,
        sqlite_where=WAITING,
        postgresql_where=WAITING,
    )
    op.create_index("ix_refresh_token_expires_at", "refresh_token", ["expires_at"])
    op.create_index("ix_melding_bericht_kanaal_at", "melding_bericht", ["kanaal", "at"])
    op.add_column(
        "dav_collection", sa.Column("pruned_seq", sa.Integer(), nullable=False, server_default="0")
    )
    for name, table, _column in REDUNDANT:
        op.drop_index(name, table_name=table)


def downgrade() -> None:
    for name, table, column in reversed(REDUNDANT):
        op.create_index(name, table, [column])
    op.drop_column("dav_collection", "pruned_seq")
    op.drop_index("ix_melding_bericht_kanaal_at", table_name="melding_bericht")
    op.drop_index("ix_refresh_token_expires_at", table_name="refresh_token")
    op.drop_index("ux_job_key_queued", table_name="job")
