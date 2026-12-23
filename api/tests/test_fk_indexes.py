"""Every foreign key has an index that starts with its column (migration 0073).

Without one, deleting a parent row (a file, a user, a blob) makes the database scan the whole
child table per deleted row to apply ON DELETE CASCADE / SET NULL. That is what made emptying the
trash take minutes once media_listen and playback_state had grown. A new foreign key without an
index fails here: add `index=True` to the column (and the index to its migration)."""

import importlib
import pkgutil

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

import app
from app.db import get_engine
from app.models import Base
from tests.test_migration_0006 import migrate
from tests.test_migration_0007 import schema, settings_at

MIGRATION = importlib.import_module("migrations.versions.0073_fk_indexes")


def _all_models() -> None:
    # Plugin modules declare their own tables on Base; import them all so none is missed
    for module in pkgutil.walk_packages(app.__path__, "app."):
        try:
            importlib.import_module(module.name)
        except Exception:  # noqa: BLE001, S112 - optional extras (e.g. a missing system library)
            continue


def _unindexed() -> list[tuple[str, tuple[str, ...]]]:
    _all_models()
    missing = []
    for table in Base.metadata.sorted_tables:
        leads = [tuple(c.name for c in table.primary_key.columns)]
        leads += [tuple(c.name for c in ix.columns) for ix in table.indexes]
        leads += [
            tuple(c.name for c in uc.columns)
            for uc in table.constraints
            if type(uc).__name__ == "UniqueConstraint"
        ]
        for fk in table.foreign_key_constraints:
            cols = tuple(c.name for c in fk.columns)
            if not any(lead[: len(cols)] == cols for lead in leads):
                missing.append((table.name, cols))
    return missing


def test_every_foreign_key_has_an_index():
    assert _unindexed() == []


def _ours(change) -> bool:
    names = {f"ix_{t}_{c}" for t, c in MIGRATION.FK_COLUMNS}
    return any(name in repr(change) for name in names)


@pytest.mark.anyio
async def test_migration_matches_the_models_and_goes_back(tmp_path):
    settings = settings_at(tmp_path, "db")
    await migrate(settings, command.upgrade, "head")

    def diff(connection):
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": False}
        )
        return compare_metadata(context, Base.metadata)

    async with get_engine(settings).connect() as conn:
        changes = await conn.run_sync(diff)
    assert [c for c in changes if _ours(c)] == []

    def index_names(tables) -> set[str]:
        return {n for t in tables.values() if isinstance(t, dict) for n in t.get("indexes", {})}

    await migrate(settings, command.downgrade, "0072")
    assert "ix_media_listen_node_id" not in index_names(await schema(settings))
    await migrate(settings, command.upgrade, "head")
    names = index_names(await schema(settings))
    assert {"ix_media_listen_node_id", "ix_playback_state_node_id", "ix_version_blob_id"} <= names
