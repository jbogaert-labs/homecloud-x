"""Indexes on foreign-key columns that had none

Revision ID: 0073
Revises: 0072
Create Date: 2026-12-22 12:30:00.000000

65 foreign keys had no index that starts with their column. Deleting a row in the parent table
(a file in `node`, a `user`, a `blob`) then makes the database scan the whole child table for
each deleted row, to apply ON DELETE CASCADE / SET NULL or to check the reference. Measured on
PostgreSQL with 600,000 rows in media_listen and 100,000 in playback_state: deleting 200 files
took 10.2 s, of which 10.1 s went to those two checks; with the indexes it takes 38 ms. Garbage
collection of orphan blobs did a full scan of `version` per blob (17 ms each at 200,000
versions, 0.03 ms with an index on version.blob_id).

Each index is named ix_<table>_<column>, the name SQLAlchemy gives `index=True` in the models.
tests/test_fk_indexes.py keeps new foreign keys from coming in without one.

Chain: ... -> 0071 (photo_info) -> 0072 (nas_map_read_only) -> 0073 (this one).
"""

from alembic import op

revision = "0073"
down_revision = "0072"
branch_labels = None
depends_on = None

FK_COLUMNS = (
    ("activity", "actor_id"),
    ("album", "cover_id"),
    ("album_item", "added_by"),
    ("album_skip", "node_id"),
    ("analysis", "owner_id"),
    ("arr_cleanup", "library_id"),
    ("arr_request", "decided_by"),
    ("arr_request", "wanted_id"),
    ("arr_subtitle", "sub_node_id"),
    ("arr_upscale", "created_by"),
    ("arr_upscale", "result_node_id"),
    ("arr_wanted", "added_by"),
    ("arr_whisper", "created_by"),
    ("arr_whisper", "result_node_id"),
    ("book", "added_by"),
    ("book_author", "added_by"),
    ("book_grab", "started_by"),
    ("budget_book", "owner_id"),
    ("budget_category", "group_id"),
    ("budget_payee", "category_id"),
    ("budget_schedule", "account_id"),
    ("budget_schedule", "book_id"),
    ("budget_schedule", "category_id"),
    ("budget_schedule", "payee_id"),
    ("budget_tx", "payee_id"),
    ("chat_message", "node_id"),
    ("chat_message", "user_id"),
    ("chat_room", "created_by"),
    ("comment", "author_id"),
    ("dl_item", "user_id"),
    ("face", "suggest_id"),
    ("face_person", "person_id"),
    ("face_scan", "owner_id"),
    ("find_command", "created_by"),
    ("food_log", "item_id"),
    ("food_meal_item", "item_id"),
    ("home_item", "folder_id"),
    ("home_log", "user_id"),
    ("media_listen", "node_id"),
    ("media_playlist_item", "node_id"),
    ("media_show", "folder_id"),
    ("media_sub_offset", "node_id"),
    ("melding_gelezen", "probleem_id"),
    ("node_origin", "created_by"),
    ("office_session", "owner_id"),
    ("opnsense_backup", "created_by"),
    ("person", "cover_node"),
    ("photo_ocr", "owner_id"),
    ("playback_state", "node_id"),
    ("refresh_token", "user_id"),
    ("share", "owner_id"),
    ("shop_item", "added_by"),
    ("sync_folder", "node_id"),
    ("torrent_download", "library_id"),
    ("torrent_download", "started_by"),
    ("transfer", "folder_id"),
    ("transfer", "share_id"),
    ("upload", "created_by"),
    ("upload", "owner_id"),
    ("upload", "parent_id"),
    ("version", "blob_id"),
    ("version", "replaced_by"),
    ("workout_photo", "node_id"),
    ("workout_routine_item", "exercise_id"),
    ("workout_session", "routine_id"),
)


def upgrade() -> None:
    for table, column in FK_COLUMNS:
        op.create_index(f"ix_{table}_{column}", table, [column], if_not_exists=True)


def downgrade() -> None:
    for table, column in reversed(FK_COLUMNS):
        op.drop_index(f"ix_{table}_{column}", table_name=table, if_exists=True)
