# ruff: noqa: E501 - frozen SQL, one statement per line
"""user_usage: a per-user storage counter kept by triggers

Revision ID: 0075
Revises: 0074
Create Date: 2026-12-22 14:00:00.000000

What a user stores (files outside and in the trash, their count, and earlier versions) was
summed on every app start, token refresh, upload and bell: 100-600 ms per call at 300,000 files
on PostgreSQL. This table holds those numbers per user, and triggers on node, version and user
keep them exact in the same transaction as each change (app/usage_counter.py). Filled from the
data here (node.dead says what is in the trash, kept by the triggers of 0010/0013).

Chain: ... -> 0072 (nas_map_read_only) -> 0073 (fk_indexes) -> 0074 (unique_live_name)
-> 0075 (this one).
"""

import sqlalchemy as sa
from alembic import op

revision = "0075"
down_revision = "0074"
branch_labels = None
depends_on = None

# Frozen copies of app/usage_counter.py at this revision (a later change gets its own migration)
SQLITE_CREATE = (
    'CREATE TRIGGER uu_user_ai AFTER INSERT ON "user" BEGIN INSERT INTO user_usage (user_id) VALUES (NEW.id); END',
    'CREATE TRIGGER uu_user_ad AFTER DELETE ON "user" BEGIN DELETE FROM user_usage WHERE user_id = OLD.id; END',
    "CREATE TRIGGER uu_node_ai AFTER INSERT ON node BEGIN UPDATE user_usage SET files_bytes = files_bytes + (CASE WHEN NEW.kind = 'file' AND NEW.dead = 0 THEN NEW.size ELSE 0 END), trash_bytes = trash_bytes + (CASE WHEN NEW.kind = 'file' AND NEW.dead <> 0 THEN NEW.size ELSE 0 END), file_count = file_count + (CASE WHEN NEW.kind = 'file' AND NEW.dead = 0 THEN 1 ELSE 0 END), versions_bytes = versions_bytes + (0) WHERE user_id = NEW.owner_id; END",
    "CREATE TRIGGER uu_node_bd BEFORE DELETE ON node BEGIN UPDATE user_usage SET files_bytes = files_bytes - (CASE WHEN OLD.kind = 'file' AND OLD.dead = 0 THEN OLD.size ELSE 0 END), trash_bytes = trash_bytes - (CASE WHEN OLD.kind = 'file' AND OLD.dead <> 0 THEN OLD.size ELSE 0 END), file_count = file_count - (CASE WHEN OLD.kind = 'file' AND OLD.dead = 0 THEN 1 ELSE 0 END), versions_bytes = versions_bytes - (COALESCE((SELECT SUM(size) FROM version WHERE node_id = OLD.id), 0)) WHERE user_id = OLD.owner_id; END",
    "CREATE TRIGGER uu_node_au AFTER UPDATE OF size, kind, owner_id, dead ON node BEGIN UPDATE user_usage SET files_bytes = files_bytes - (CASE WHEN OLD.kind = 'file' AND OLD.dead = 0 THEN OLD.size ELSE 0 END), trash_bytes = trash_bytes - (CASE WHEN OLD.kind = 'file' AND OLD.dead <> 0 THEN OLD.size ELSE 0 END), file_count = file_count - (CASE WHEN OLD.kind = 'file' AND OLD.dead = 0 THEN 1 ELSE 0 END), versions_bytes = versions_bytes - (CASE WHEN OLD.owner_id <> NEW.owner_id THEN COALESCE((SELECT SUM(size) FROM version WHERE node_id = OLD.id), 0) ELSE 0 END) WHERE user_id = OLD.owner_id; UPDATE user_usage SET files_bytes = files_bytes + (CASE WHEN NEW.kind = 'file' AND NEW.dead = 0 THEN NEW.size ELSE 0 END), trash_bytes = trash_bytes + (CASE WHEN NEW.kind = 'file' AND NEW.dead <> 0 THEN NEW.size ELSE 0 END), file_count = file_count + (CASE WHEN NEW.kind = 'file' AND NEW.dead = 0 THEN 1 ELSE 0 END), versions_bytes = versions_bytes + (CASE WHEN OLD.owner_id <> NEW.owner_id THEN COALESCE((SELECT SUM(size) FROM version WHERE node_id = NEW.id), 0) ELSE 0 END) WHERE user_id = NEW.owner_id; END",
    "CREATE TRIGGER uu_version_ai AFTER INSERT ON version BEGIN UPDATE user_usage SET versions_bytes = versions_bytes + NEW.size WHERE user_id = (SELECT owner_id FROM node WHERE id = NEW.node_id); END",
    "CREATE TRIGGER uu_version_ad AFTER DELETE ON version BEGIN UPDATE user_usage SET versions_bytes = versions_bytes - OLD.size WHERE user_id = (SELECT owner_id FROM node WHERE id = OLD.node_id); END",
    "CREATE TRIGGER uu_version_au AFTER UPDATE OF size, node_id ON version BEGIN UPDATE user_usage SET versions_bytes = versions_bytes - OLD.size WHERE user_id = (SELECT owner_id FROM node WHERE id = OLD.node_id); UPDATE user_usage SET versions_bytes = versions_bytes + NEW.size WHERE user_id = (SELECT owner_id FROM node WHERE id = NEW.node_id); END",
)

PG_CREATE = (
    "CREATE OR REPLACE FUNCTION uu_user_ai() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN INSERT INTO user_usage (user_id) VALUES (NEW.id); RETURN NULL; END $$",
    'CREATE TRIGGER uu_user_ai AFTER INSERT ON "user" FOR EACH ROW EXECUTE FUNCTION uu_user_ai()',
    "CREATE OR REPLACE FUNCTION uu_user_ad() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN DELETE FROM user_usage WHERE user_id = OLD.id; RETURN NULL; END $$",
    'CREATE TRIGGER uu_user_ad AFTER DELETE ON "user" FOR EACH ROW EXECUTE FUNCTION uu_user_ad()',
    "CREATE OR REPLACE FUNCTION uu_node_ai() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN UPDATE user_usage SET files_bytes = files_bytes + (CASE WHEN NEW.kind = 'file' AND NEW.dead = 0 THEN NEW.size ELSE 0 END), trash_bytes = trash_bytes + (CASE WHEN NEW.kind = 'file' AND NEW.dead <> 0 THEN NEW.size ELSE 0 END), file_count = file_count + (CASE WHEN NEW.kind = 'file' AND NEW.dead = 0 THEN 1 ELSE 0 END), versions_bytes = versions_bytes + (0) WHERE user_id = NEW.owner_id; RETURN NULL; END $$",
    "CREATE TRIGGER uu_node_ai AFTER INSERT ON node FOR EACH ROW EXECUTE FUNCTION uu_node_ai()",
    "CREATE OR REPLACE FUNCTION uu_node_bd() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN UPDATE user_usage SET files_bytes = files_bytes - (CASE WHEN OLD.kind = 'file' AND OLD.dead = 0 THEN OLD.size ELSE 0 END), trash_bytes = trash_bytes - (CASE WHEN OLD.kind = 'file' AND OLD.dead <> 0 THEN OLD.size ELSE 0 END), file_count = file_count - (CASE WHEN OLD.kind = 'file' AND OLD.dead = 0 THEN 1 ELSE 0 END), versions_bytes = versions_bytes - (COALESCE((SELECT SUM(size) FROM version WHERE node_id = OLD.id), 0)) WHERE user_id = OLD.owner_id; RETURN OLD; END $$",
    "CREATE TRIGGER uu_node_bd BEFORE DELETE ON node FOR EACH ROW EXECUTE FUNCTION uu_node_bd()",
    "CREATE OR REPLACE FUNCTION uu_node_au() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN UPDATE user_usage SET files_bytes = files_bytes - (CASE WHEN OLD.kind = 'file' AND OLD.dead = 0 THEN OLD.size ELSE 0 END), trash_bytes = trash_bytes - (CASE WHEN OLD.kind = 'file' AND OLD.dead <> 0 THEN OLD.size ELSE 0 END), file_count = file_count - (CASE WHEN OLD.kind = 'file' AND OLD.dead = 0 THEN 1 ELSE 0 END), versions_bytes = versions_bytes - (CASE WHEN OLD.owner_id <> NEW.owner_id THEN COALESCE((SELECT SUM(size) FROM version WHERE node_id = OLD.id), 0) ELSE 0 END) WHERE user_id = OLD.owner_id; UPDATE user_usage SET files_bytes = files_bytes + (CASE WHEN NEW.kind = 'file' AND NEW.dead = 0 THEN NEW.size ELSE 0 END), trash_bytes = trash_bytes + (CASE WHEN NEW.kind = 'file' AND NEW.dead <> 0 THEN NEW.size ELSE 0 END), file_count = file_count + (CASE WHEN NEW.kind = 'file' AND NEW.dead = 0 THEN 1 ELSE 0 END), versions_bytes = versions_bytes + (CASE WHEN OLD.owner_id <> NEW.owner_id THEN COALESCE((SELECT SUM(size) FROM version WHERE node_id = NEW.id), 0) ELSE 0 END) WHERE user_id = NEW.owner_id; RETURN NULL; END $$",
    "CREATE TRIGGER uu_node_au AFTER UPDATE OF size, kind, owner_id, dead ON node FOR EACH ROW EXECUTE FUNCTION uu_node_au()",
    "CREATE OR REPLACE FUNCTION uu_version_ai() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN UPDATE user_usage SET versions_bytes = versions_bytes + NEW.size WHERE user_id = (SELECT owner_id FROM node WHERE id = NEW.node_id); RETURN NULL; END $$",
    "CREATE TRIGGER uu_version_ai AFTER INSERT ON version FOR EACH ROW EXECUTE FUNCTION uu_version_ai()",
    "CREATE OR REPLACE FUNCTION uu_version_ad() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN UPDATE user_usage SET versions_bytes = versions_bytes - OLD.size WHERE user_id = (SELECT owner_id FROM node WHERE id = OLD.node_id); RETURN NULL; END $$",
    "CREATE TRIGGER uu_version_ad AFTER DELETE ON version FOR EACH ROW EXECUTE FUNCTION uu_version_ad()",
    "CREATE OR REPLACE FUNCTION uu_version_au() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN UPDATE user_usage SET versions_bytes = versions_bytes - OLD.size WHERE user_id = (SELECT owner_id FROM node WHERE id = OLD.node_id); UPDATE user_usage SET versions_bytes = versions_bytes + NEW.size WHERE user_id = (SELECT owner_id FROM node WHERE id = NEW.node_id); RETURN NULL; END $$",
    "CREATE TRIGGER uu_version_au AFTER UPDATE OF size, node_id ON version FOR EACH ROW EXECUTE FUNCTION uu_version_au()",
)

SQLITE_DROP = (
    "DROP TRIGGER IF EXISTS uu_user_ai",
    "DROP TRIGGER IF EXISTS uu_user_ad",
    "DROP TRIGGER IF EXISTS uu_node_ai",
    "DROP TRIGGER IF EXISTS uu_node_bd",
    "DROP TRIGGER IF EXISTS uu_node_au",
    "DROP TRIGGER IF EXISTS uu_version_ai",
    "DROP TRIGGER IF EXISTS uu_version_ad",
    "DROP TRIGGER IF EXISTS uu_version_au",
)

PG_DROP = (
    'DROP TRIGGER IF EXISTS uu_user_ai ON "user"',
    "DROP FUNCTION IF EXISTS uu_user_ai()",
    'DROP TRIGGER IF EXISTS uu_user_ad ON "user"',
    "DROP FUNCTION IF EXISTS uu_user_ad()",
    "DROP TRIGGER IF EXISTS uu_node_ai ON node",
    "DROP FUNCTION IF EXISTS uu_node_ai()",
    "DROP TRIGGER IF EXISTS uu_node_bd ON node",
    "DROP FUNCTION IF EXISTS uu_node_bd()",
    "DROP TRIGGER IF EXISTS uu_node_au ON node",
    "DROP FUNCTION IF EXISTS uu_node_au()",
    "DROP TRIGGER IF EXISTS uu_version_ai ON version",
    "DROP FUNCTION IF EXISTS uu_version_ai()",
    "DROP TRIGGER IF EXISTS uu_version_ad ON version",
    "DROP FUNCTION IF EXISTS uu_version_ad()",
    "DROP TRIGGER IF EXISTS uu_version_au ON version",
    "DROP FUNCTION IF EXISTS uu_version_au()",
)

RECOUNT = (
    "DELETE FROM user_usage",
    "INSERT INTO user_usage (user_id, files_bytes, trash_bytes, versions_bytes, file_count) SELECT u.id, COALESCE((SELECT SUM(n.size) FROM node n WHERE n.owner_id = u.id AND n.kind = 'file' AND n.dead = 0), 0), COALESCE((SELECT SUM(n.size) FROM node n WHERE n.owner_id = u.id AND n.kind = 'file' AND n.dead <> 0), 0), COALESCE((SELECT SUM(v.size) FROM version v JOIN node n ON n.id = v.node_id WHERE n.owner_id = u.id), 0), (SELECT COUNT(*) FROM node n WHERE n.owner_id = u.id AND n.kind = 'file' AND n.dead = 0) FROM \"user\" u",
)


def upgrade() -> None:
    op.create_table(
        "user_usage",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("files_bytes", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("trash_bytes", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("versions_bytes", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("file_count", sa.BigInteger(), server_default="0", nullable=False),
        sa.PrimaryKeyConstraint("user_id"),
    )
    pg = op.get_bind().dialect.name == "postgresql"
    for sql in PG_CREATE if pg else SQLITE_CREATE:
        op.execute(sql)
    for sql in RECOUNT:
        op.execute(sql)


def downgrade() -> None:
    pg = op.get_bind().dialect.name == "postgresql"
    for sql in PG_DROP if pg else SQLITE_DROP:
        op.execute(sql)
    op.drop_table("user_usage")
