"""The per-user storage counter (migration 0075): table user_usage, kept by database triggers.

The same four numbers as usage.UserUsage: files outside the trash (bytes and count), files in
the trash, and all earlier versions of the user's files. Summing them per request took 100-600 ms
at 300,000 files on PostgreSQL (nakijkronde 22/12, 1.5), on every app start, token refresh,
upload (the quota check) and bell. The triggers change the row in the same transaction as the
change itself, so it is always exact:

- node: a file inserted, deleted, resized, given to another owner (its versions move along) or
  moved in or out of the trash. "In the trash" is node.dead, which the triggers of 0010/0013 keep
  for the node and everything under it; each of those updates fires the trigger here too.
- version: an earlier version inserted, deleted or resized.
- user: a new user gets a row of zeros, a removed user loses his row.

A node that is deleted takes its versions along (ON DELETE CASCADE): its BEFORE DELETE trigger
subtracts them, and the version trigger of the cascade then finds no node and does nothing
(SQLite and PostgreSQL both no longer show the node to the triggers of the cascade).

RECOUNT sets every row from the data itself: in the migration, after db-copy (which copies with
the triggers of node off) and after search-triggers (which repairs node.dead).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import UsageCounter

RECOUNT = (
    "DELETE FROM user_usage",
    "INSERT INTO user_usage (user_id, files_bytes, trash_bytes, versions_bytes, file_count) "
    "SELECT u.id, "
    "COALESCE((SELECT SUM(n.size) FROM node n WHERE n.owner_id = u.id AND n.kind = 'file' "
    "AND n.dead = 0), 0), "
    "COALESCE((SELECT SUM(n.size) FROM node n WHERE n.owner_id = u.id AND n.kind = 'file' "
    "AND n.dead <> 0), 0), "
    "COALESCE((SELECT SUM(v.size) FROM version v JOIN node n ON n.id = v.node_id "
    "WHERE n.owner_id = u.id), 0), "
    "(SELECT COUNT(*) FROM node n WHERE n.owner_id = u.id AND n.kind = 'file' AND n.dead = 0) "
    'FROM "user" u',
)

_VERSIONS = "COALESCE((SELECT SUM(size) FROM version WHERE node_id = {r}.id), 0)"
_OWNER_OF = "(SELECT owner_id FROM node WHERE id = {r}.node_id)"


def _node(r: str, sign: str, versions: str = "0") -> str:
    """Count node row r (NEW or OLD) in (+) or out (-) for its owner; versions: bytes of
    versions that move along."""
    live = f"{r}.kind = 'file' AND {r}.dead = 0"
    gone = f"{r}.kind = 'file' AND {r}.dead <> 0"
    return (
        "UPDATE user_usage SET "
        f"files_bytes = files_bytes {sign} (CASE WHEN {live} THEN {r}.size ELSE 0 END), "
        f"trash_bytes = trash_bytes {sign} (CASE WHEN {gone} THEN {r}.size ELSE 0 END), "
        f"file_count = file_count {sign} (CASE WHEN {live} THEN 1 ELSE 0 END), "
        f"versions_bytes = versions_bytes {sign} ({versions}) "
        f"WHERE user_id = {r}.owner_id;"
    )


def _version(r: str, sign: str) -> str:
    return (
        f"UPDATE user_usage SET versions_bytes = versions_bytes {sign} {r}.size "
        f"WHERE user_id = {_OWNER_OF.format(r=r)};"
    )


_MOVED = "CASE WHEN OLD.owner_id <> NEW.owner_id THEN {v} ELSE 0 END"

# (name, timing and event, table, body): one body for SQLite and PostgreSQL
_TRIGGERS: tuple[tuple[str, str, str, str], ...] = (
    (
        "uu_user_ai",
        "AFTER INSERT",
        '"user"',
        "INSERT INTO user_usage (user_id) VALUES (NEW.id);",
    ),
    ("uu_user_ad", "AFTER DELETE", '"user"', "DELETE FROM user_usage WHERE user_id = OLD.id;"),
    ("uu_node_ai", "AFTER INSERT", "node", _node("NEW", "+")),
    ("uu_node_bd", "BEFORE DELETE", "node", _node("OLD", "-", _VERSIONS.format(r="OLD"))),
    (
        "uu_node_au",
        "AFTER UPDATE OF size, kind, owner_id, dead",
        "node",
        _node("OLD", "-", _MOVED.format(v=_VERSIONS.format(r="OLD")))
        + " "
        + _node("NEW", "+", _MOVED.format(v=_VERSIONS.format(r="NEW"))),
    ),
    ("uu_version_ai", "AFTER INSERT", "version", _version("NEW", "+")),
    ("uu_version_ad", "AFTER DELETE", "version", _version("OLD", "-")),
    (
        "uu_version_au",
        "AFTER UPDATE OF size, node_id",
        "version",
        _version("OLD", "-") + " " + _version("NEW", "+"),
    ),
)

# (name, table as regclass::text spells it: "user" with quotes)
NAMES: tuple[tuple[str, str], ...] = tuple((n, t) for n, _w, t, _b in _TRIGGERS)
TRIGGER_NAMES = frozenset(n for n, _t in NAMES)


def create_sql(dialect: str) -> list[str]:
    """The statements that create the triggers (and on PostgreSQL their functions)."""
    out: list[str] = []
    for name, when, table, body in _TRIGGERS:
        if dialect == "postgresql":
            ret = "OLD" if when.startswith("BEFORE DELETE") else "NULL"
            out.append(
                f"CREATE OR REPLACE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$ "
                f"BEGIN {body} RETURN {ret}; END $$"
            )
            out.append(
                f"CREATE TRIGGER {name} {when} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()"
            )
        else:
            out.append(f"CREATE TRIGGER {name} {when} ON {table} BEGIN {body} END")
    return out


def drop_sql(dialect: str) -> list[str]:
    out: list[str] = []
    for name, _when, table, _body in _TRIGGERS:
        if dialect == "postgresql":
            out.append(f"DROP TRIGGER IF EXISTS {name} ON {table}")
            out.append(f"DROP FUNCTION IF EXISTS {name}()")
        else:
            out.append(f"DROP TRIGGER IF EXISTS {name}")
    return out


async def recount(session: AsyncSession) -> None:
    """Every row from the data itself (in the transaction of the caller)."""
    for sql in RECOUNT:
        await session.execute(text(sql))


async def used_bytes(session: AsyncSession, user_id: uuid.UUID) -> int | None:
    """What counts against the quota for this user; None if he has no row."""
    row = (
        await session.execute(
            select(
                UsageCounter.files_bytes + UsageCounter.trash_bytes + UsageCounter.versions_bytes
            ).where(UsageCounter.user_id == user_id)
        )
    ).first()
    return None if row is None else int(row[0])
