"""Databasemigraties met Alembic, automatisch bij het starten van de app."""

import logging
import sys
from functools import partial
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import Settings
from app.db import get_engine, sqlite_path, sqlite_pragmas, unlimited, wal_truncate_retry

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"
# Zo lang hooguit probeert checkpoint() de WAL leeg te maken (bij het starten is er geen lezer)
CHECKPOINT_BUDGET = 10.0  # s

# De sleutel van het slot rond de upgrade op PostgreSQL (pg_advisory_xact_lock)
UPGRADE_LOCK = 0x706C6D67  # "plmg"

log = logging.getLogger("platform.migrate")


def alembic_config(url: str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def head_revision() -> str | None:
    """De laatste migratie in de code (voor /health/details)."""
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(alembic_config("sqlite://")).get_current_head()


async def upgrade(settings: Settings) -> None:
    cfg = alembic_config(settings.db_url)

    def _run(connection) -> None:
        cfg.attributes["connection"] = connection
        # Voor migraties die tijden omzetten (0006: de terugvaldatum van foto's)
        cfg.attributes["timezone"] = settings.timezone
        if connection.dialect.name == "postgresql":
            # Twee app-processen die tegelijk starten (overlap bij een overschakeling): de
            # tweede wacht tot de eerste klaar is en vindt dan niets meer te doen, in plaats van
            # te stoppen op alembic_version (bugaudit M5). Los bij de commit.
            connection.exec_driver_sql(f"SELECT pg_advisory_xact_lock({UPGRADE_LOCK})")
        now = MigrationContext.configure(connection).get_current_revision()
        if now == (head := head_revision()):
            return command.upgrade(cfg, "head")
        # Deze twee regels leest infra/single/install.sh (migrating): zolang wacht hij.
        # print: tijdens het starten heeft de log van de app nog geen uitvoer voor info
        # stderr: de uitvoer van een opdracht (app.cli, zoekbench) blijft schoon
        say = partial(print, file=sys.stderr, flush=True)
        say(f"Database bijwerken: begin ({now or 'leeg'} -> {head})")
        try:
            command.upgrade(cfg, "head")
        finally:
            say("Database bijwerken: klaar")

    if settings.db_url.startswith("sqlite") and sqlite_path(settings.db_url) is None:
        # SQLite in het geheugen: dat moet de verbinding van de app zijn, anders migreert een
        # tweede engine een andere database
        async with get_engine(settings).begin() as conn:
            await conn.run_sync(_run)
    else:
        if sqlite_path(settings.db_url) is None:  # PostgreSQL, al transactioneel
            engine = get_engine(unlimited(settings))  # een index op een grote tabel mag lang duren
        else:
            engine = _sqlite_migration_engine(settings.db_url)
        try:
            async with engine.begin() as conn:
                await conn.run_sync(_run)
        finally:
            await engine.dispose()
    await checkpoint(settings)
    # Wat de database na de migratie kan (de FTS-tabellen van 0010 of niet): één keer lezen,
    # dan hoeft de eerste zoekvraag dat niet te doen. Hier geïmporteerd: zoeken trekt de
    # routers mee, en de CLI importeert dit bestand ook
    from app.search import engine as search_engine

    search_engine.forget(settings.db_url)
    async with get_engine(settings).connect() as conn:
        await search_engine.read_conn_info(conn)


def _sqlite_migration_engine(url: str) -> AsyncEngine:
    """Een eigen engine voor de migraties op SQLite, waarin ook het schema transactioneel is.

    De sqlite3-module opent pas een transactie vóór een INSERT of UPDATE: een CREATE TABLE of
    ALTER TABLE ervoor wordt meteen vastgelegd. Stopt een upgrade halverwege (een fout in een
    latere migratie, een gestopte container, een volle schijf), dan bleven die tabellen staan
    terwijl alembic_version op de oude revisie bleef, en startte de app daarna niet meer
    ("table ... already exists"). Hier zet de driver geen eigen BEGIN/COMMIT meer
    (isolation_level None) en opent SQLAlchemy de transactie zelf met BEGIN: schema en
    alembic_version slagen samen of rollen samen terug, zoals op PostgreSQL."""
    engine = create_async_engine(url, poolclass=NullPool, hide_parameters=True)

    @event.listens_for(engine.sync_engine, "connect")
    def _connect(conn, record) -> None:
        sqlite_pragmas(conn, record)
        conn.isolation_level = None

    @event.listens_for(engine.sync_engine, "begin")
    def _begin(conn) -> None:
        # Een gewone (uitgestelde) BEGIN: het schrijfslot pas bij de eerste schemawijziging. Staat
        # de database al op head, dan leest de upgrade alleen en wacht hij op niemand; met BEGIN
        # IMMEDIATE wachtte elke start op een schrijver die nog bezig was (en stopte na 5 s)
        conn.exec_driver_sql("BEGIN")

    return engine


async def checkpoint(settings: Settings) -> bool:
    """Na een migratie de WAL leeg (§3.1a): alle migraties lopen in één transactie, dus dit kan
    pas na de commit. Zo staat na een downgrade van 0011 niets van de gezichten meer in -wal.
    False als een lezer het tegenhield (in de log alleen de getallen)."""
    path = sqlite_path(settings.db_url)
    if path is None:
        return True
    found = await wal_truncate_retry(path, CHECKPOINT_BUDGET)
    if found.busy:
        log.warning(
            "checkpoint na de migratie niet gelukt: busy=%d log=%d done=%d",
            found.busy,
            found.log,
            found.done,
        )
    return not found.busy
