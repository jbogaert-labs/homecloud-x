"""Alle vaste sleutels van een gebruiker die los van het wachtwoord blijven werken: app-wachtwoorden
(WebDAV, NAS, printen), de geheime adressen van agenda's, de boekenkalender en webscraper-feeds,
de sleutels van gekoppelde telefoons, de sleutel van Websites volgen en het onderwerp voor
meldingen (ntfy).

Een nieuw wachtwoord trekt ze standaard mee in (routers/auth.py). Een reset door een beheerder
trekt ze altijd in, en dan ook de passkeys. Een nieuwe soort sleutel in een model of instelling
hoort hier ook; tests/test_devicekeys.py bewaakt de modellen."""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import ntfy
from app.boeken import FEED_SETTING
from app.models import (
    AppPassword,
    DavCollection,
    FindDevice,
    NcLoginFlow,
    Passkey,
    PhoneLink,
    ScrapeJob,
    Setting,
)


async def _edit(session: AsyncSession, key: str, change) -> None:
    row = await session.get(Setting, key, populate_existing=True)
    if row is None or not isinstance(row.value, dict):
        return
    new = change(dict(row.value))
    if new != row.value:
        row.value = new


async def revoke_all(
    session: AsyncSession, user_id: uuid.UUID, login: str, *, passkeys: bool = False
) -> None:
    """Trekt ze allemaal in; de aanroeper commit. login: het e-mailadres (voor de inlogflow van
    Nextcloud). passkeys: ook de passkeys, na een reset door een beheerder."""
    # Hier en niet bovenaan: app.nas laadt de routers, en de kern laadt geen plugins
    from app import ntfy_client, websites
    from app.nas import smb

    gone = {
        str(i)
        for i in await session.scalars(select(AppPassword.id).where(AppPassword.user_id == user_id))
    }
    quiet = {"synchronize_session": False}
    for query in (
        delete(AppPassword).where(AppPassword.user_id == user_id),
        delete(NcLoginFlow).where(NcLoginFlow.login_name == login),
        update(DavCollection).where(DavCollection.owner_id == user_id).values(feed_key=None),
        update(ScrapeJob).where(ScrapeJob.user_id == user_id).values(feed_key=None),
        update(FindDevice).where(FindDevice.user_id == user_id).values(token_hash=None),
        update(PhoneLink).where(PhoneLink.user_id == user_id).values(token_hash=None),
    ):
        await session.execute(query.execution_options(**quiet))
    if passkeys:
        await session.execute(
            delete(Passkey).where(Passkey.user_id == user_id).execution_options(**quiet)
        )
    me = str(user_id)
    await _edit(
        session,
        ntfy.KEY,
        lambda v: {k: e for k, e in v.items() if me not in (e, isinstance(e, dict) and e["user"])},
    )
    for key in (websites.KEYS, FEED_SETTING):
        await _edit(session, key, lambda v: {u: k for u, k in v.items() if u != me})

    def without_hashes(value: dict) -> dict:
        hashes = value.get("hashes")
        if isinstance(hashes, dict):
            value["hashes"] = {k: v for k, v in hashes.items() if k not in gone}
        return value

    await _edit(session, smb.KEY, without_hashes)
    # Als laatste: dit commit zelf (het oude onderwerp ook weg uit Pushmeldingen)
    await ntfy_client.drop_builtin(session, user_id)
