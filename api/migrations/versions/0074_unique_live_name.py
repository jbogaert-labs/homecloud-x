"""One live name per folder: unique index on (parent_id, lower(name))

Revision ID: 0074
Revises: 0073
Create Date: 2026-12-22 14:00:00.000000

The API refused a second file or folder with the same name in a folder (without regard to case)
by checking first and inserting after. Requests that arrived together all passed the check: ten
"new folder" requests with one name made ten folders. The partial unique index
ux_node_parent_live_name now holds that rule in the database for everything that is not in the
trash; the API turns a hit on it into 409 name_taken.

Folders that already hold such twins keep all of them: the oldest keeps its name, the others get
the name the API gives a copy ("Photos (1)", "a (2).txt"), and each rename is logged. Nothing is
deleted or moved. The downgrade drops the index and keeps the new names.

Chain: ... -> 0072 (nas_map_read_only) -> 0073 (fk_indexes) -> 0074 (this one).
"""

import logging

import sqlalchemy as sa
from alembic import op

from app.text import fold

revision = "0074"
down_revision = "0073"
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")

INDEX = "ux_node_parent_live_name"
MAX_NAME = 255


def numbered(name: str, i: int) -> str:
    """x.txt -> x (i).txt, cut to fit in 255 characters (frozen copy of files.numbered)."""
    stem, dot, ext = name.rpartition(".")
    if not stem:
        stem, dot, ext = name, "", ""
    tail = f" ({i}){dot}{ext}"
    if len(tail) > MAX_NAME // 2:
        stem, tail = name, f" ({i})"
    return stem[: MAX_NAME - len(tail)].rstrip() + tail


def rename_twins(bind) -> int:
    """Give every live twin but the oldest a free numbered name. Returns how many."""
    groups = bind.execute(
        sa.text(
            "SELECT parent_id, lower(name) AS low FROM node "
            "WHERE parent_id IS NOT NULL AND deleted_at IS NULL "
            "GROUP BY parent_id, lower(name) HAVING count(*) > 1"
        )
    ).all()
    renamed = 0
    for parent_id, low in groups:
        twins = bind.execute(
            sa.text(
                "SELECT id, name FROM node WHERE parent_id = :p AND deleted_at IS NULL "
                "AND lower(name) = :low ORDER BY created_at, id"
            ),
            {"p": parent_id, "low": low},
        ).all()
        siblings = bind.execute(
            sa.text("SELECT name FROM node WHERE parent_id = :p AND deleted_at IS NULL"),
            {"p": parent_id},
        ).scalars()
        taken = {n.lower() for n in siblings}
        for node_id, name in twins[1:]:
            i = 1
            while True:
                new = numbered(name, i)
                free = (
                    new.lower() not in taken
                    and not bind.execute(
                        sa.text(
                            "SELECT 1 FROM node WHERE parent_id = :p AND deleted_at IS NULL "
                            "AND lower(name) = lower(:n)"
                        ),
                        {"p": parent_id, "n": new},
                    ).first()
                )
                if free:
                    break
                i += 1
            bind.execute(
                sa.text("UPDATE node SET name = :n, search_name = :s WHERE id = :id"),
                {"n": new, "s": fold(new), "id": node_id},
            )
            taken.add(new.lower())
            renamed += 1
            log.info("0074: %s had a twin in its folder, renamed to %r", node_id, new)
    return renamed


def upgrade() -> None:
    bind = op.get_bind()
    renamed = rename_twins(bind)
    if renamed:
        log.info("0074: renamed %d twin(s); nothing was deleted", renamed)
    op.create_index(
        INDEX,
        "node",
        ["parent_id", sa.text("lower(name)")],
        unique=True,
        sqlite_where=sa.text("deleted_at IS NULL"),
        postgresql_where=sa.text("deleted_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(INDEX, table_name="node")
