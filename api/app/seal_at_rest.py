"""Bij het starten: geheimen die nog onversleuteld in de database staan (van vóór 0.10.1)
versleutelen (app/sealbox.py). Het 2FA-geheim van elke gebruiker en de geheimen van plugins.
Werkt op elke node van een cluster: een rij verandert alleen als hij nog de oude waarde heeft."""

from __future__ import annotations

import logging

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import plugins, totp
from app.config import Settings
from app.db import get_engine
from app.models import User

log = logging.getLogger("platform.auth")


async def _others(session, *, to_sealed: bool) -> int:
    """De NT-hashes van overdrachten en de geheime onderwerpen van ntfy."""
    from app import ntfy, ntfy_client, overdracht_nas

    count = 0
    for module in (overdracht_nas, ntfy, ntfy_client):
        count += await module.convert_stored(session, to_sealed=to_sealed)
    return count


async def run(settings: Settings) -> None:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        rows = (
            await session.execute(
                select(User.id, User.totp_secret, User.totp_pending).where(
                    (User.totp_secret.is_not(None)) | (User.totp_pending.is_not(None))
                )
            )
        ).all()
        sealed = 0
        for user_id, secret, pending in rows:
            for column, value in ((User.totp_secret, secret), (User.totp_pending, pending)):
                if value is None or totp.is_sealed(value):
                    continue
                await session.execute(
                    update(User)
                    .where(User.id == user_id, column == value)
                    .values({column.key: totp.seal(value)})
                    .execution_options(synchronize_session=False)
                )
                sealed += 1
        await session.commit()
        options = await plugins.seal_stored_options(session)
        from app.nas import smb

        hashes = await smb.convert_stored(session, to_sealed=True)
        hashes += await _others(session, to_sealed=True)
    if sealed or options or hashes:
        # Only counts, never a value
        log.warning(
            "Geheimen versleuteld in de database: %d 2FA-geheim(en), %d plugin-geheim(en), "
            "%d SMB-hash(es) of ntfy-onderwerp(en)",
            sealed,
            options,
            hashes,
        )


async def unseal_all(settings: Settings) -> int:
    """Before a database downgrade (app.cli db-downgrade): every sealed secret back in the plain
    form that versions before 0.10.1 read. Without this an older version cannot check a 2FA code
    (login fails), nor read plugin secrets or SMB hashes. The next start of this version seals
    them again (run). Returns how many values changed."""
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    count = 0
    async with maker() as session:
        rows = (
            await session.execute(
                select(User.id, User.totp_secret, User.totp_pending).where(
                    (User.totp_secret.is_not(None)) | (User.totp_pending.is_not(None))
                )
            )
        ).all()
        for user_id, secret, pending in rows:
            for column, value in ((User.totp_secret, secret), (User.totp_pending, pending)):
                if value is None or not totp.is_sealed(value):
                    continue
                plain = totp.reveal(value)
                if plain is None:
                    continue
                await session.execute(
                    update(User)
                    .where(User.id == user_id, column == value)
                    .values({column.key: plain})
                    .execution_options(synchronize_session=False)
                )
                count += 1
        await session.commit()
        count += await plugins.unseal_stored_options(session)
        from app.nas import smb

        count += await smb.convert_stored(session, to_sealed=False)
        count += await _others(session, to_sealed=False)
    return count
