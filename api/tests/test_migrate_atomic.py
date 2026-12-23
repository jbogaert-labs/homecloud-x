"""Een upgrade op SQLite die halverwege stopt, laat niets achter (bugaudit H1).

De sqlite3-module legde een CREATE TABLE vóór de eerste INSERT of UPDATE meteen vast. Stopte een
latere migratie, dan bleven de tabellen van de eerste openstaande migratie staan terwijl
alembic_version op de oude revisie bleef: de volgende start stopte met "table ... already
exists". Nu slagen schema en alembic_version samen of rollen ze samen terug."""

import pytest
from alembic import command
from alembic.runtime.migration import HeadMaintainer

from app.migrate import upgrade
from tests.test_migration_0006 import migrate
from tests.test_migration_0007 import schema, settings_at


@pytest.mark.anyio
async def test_mislukte_upgrade_rolt_ook_het_schema_terug(tmp_path, monkeypatch):
    settings = settings_at(tmp_path, "db")
    await migrate(settings, command.upgrade, "0070")
    assert "photo_info" not in await schema(settings)

    original = HeadMaintainer.update_to_step

    def fail_after_0071(self, step):
        # 0071 (maakt photo_info) is gelukt; de migratie daarna faalt
        if "0072" in step.to_revisions:
            raise RuntimeError("migratie mislukt")
        return original(self, step)

    monkeypatch.setattr(HeadMaintainer, "update_to_step", fail_after_0071)
    with pytest.raises(RuntimeError, match="migratie mislukt"):
        await upgrade(settings)

    tables = await schema(settings)
    assert "photo_info" not in tables and "blob_color" not in tables
    monkeypatch.setattr(HeadMaintainer, "update_to_step", original)

    # De volgende start migreert gewoon verder
    await upgrade(settings)
    assert "photo_info" in await schema(settings)
