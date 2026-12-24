"""Rijen die nergens anders opgeruimd werden, na een vaste termijn weg.

Elk uur (jobs.housekeeping), in stukken met een eigen commit: zo wacht niemand lang op de eerste
keer, als er jaren in één keer weg mogen.

- refresh_token: een week na het verlopen. Elke verversing maakt een rij, dus een apparaat dat
  altijd aan staat maakt er tientallen per dag, met IP-adres en apparaat erbij. De oudste rij van
  een login die nog werkt, blijft: daar staat in wanneer je inlogde (GET /auth/sessions).
- job: een mislukte taak na 90 dagen (tot dan kan de beheerder hem opnieuw starten).
- melding_probleem: een gesloten probleem na 180 dagen zonder nieuw bericht, met zijn berichten.
- transfer_log: wie een overdracht opende (IP-adres) na 180 dagen.
- find_command: een opdracht aan een toestel na 90 dagen.
- dav_object: een grafsteen (een gewiste afspraak of contact) na 180 dagen. De collectie onthoudt
  tot waar (pruned_seq), zodat een client die langer weg was opnieuw begint.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app import jobs
from app.config import Settings
from app.db import get_engine
from app.models import (
    DavCollection,
    DavObject,
    FindCommand,
    Job,
    MeldingProbleem,
    RefreshToken,
    TransferLog,
)

log = logging.getLogger("platform.retention")

BATCH = 1000
TOKENS = timedelta(days=7)  # na het verlopen
FAILED_JOBS = timedelta(days=90)
PROBLEMS = timedelta(days=180)
TRANSFERS = timedelta(days=180)
COMMANDS = timedelta(days=90)
TOMBSTONES = timedelta(days=180)


def _old_tokens(now: datetime) -> Any:
    older, live = aliased(RefreshToken), aliased(RefreshToken)
    return and_(
        RefreshToken.expires_at < now - TOKENS,
        or_(
            select(older.id)
            .where(older.family == RefreshToken.family, older.created_at < RefreshToken.created_at)
            .exists(),
            ~select(live.id)
            .where(live.family == RefreshToken.family, live.expires_at >= now)
            .exists(),
        ),
    )


async def _delete(session: AsyncSession, model: Any, where: Any) -> int:
    total = 0
    while True:
        ids = (await session.scalars(select(model.id).where(where).limit(BATCH))).all()
        if ids:
            await session.execute(
                delete(model).where(model.id.in_(ids)).execution_options(synchronize_session=False)
            )
        await session.commit()
        total += len(ids)
        if len(ids) < BATCH:
            return total


async def _tombstones(session: AsyncSession, now: datetime) -> int:
    old = and_(DavObject.deleted.is_(True), DavObject.updated_at < now - TOMBSTONES)
    upto = (
        await session.execute(
            select(DavObject.collection_id, func.max(DavObject.seq))
            .where(old)
            .group_by(DavObject.collection_id)
        )
    ).all()
    total = 0
    for collection_id, seq in upto:
        # Eerst de grens, in dezelfde transactie als het wissen: een client met een oudere token
        # krijgt dan nooit een lijst waar een gewist item in ontbreekt
        await session.execute(
            update(DavCollection)
            .where(DavCollection.id == collection_id, DavCollection.pruned_seq < seq)
            .values(pruned_seq=seq)
            .execution_options(synchronize_session=False)
        )
        result = await session.execute(
            delete(DavObject)
            .where(DavObject.collection_id == collection_id, DavObject.seq <= seq, old)
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        total += result.rowcount or 0
    await session.commit()
    return total


async def run(settings: Settings, now: datetime | None = None) -> dict[str, int]:
    """Eén ronde; per tabel hoeveel er weg is (alleen waar er iets weg ging)."""
    now = now or jobs.now()
    rules = {
        RefreshToken: _old_tokens(now),
        Job: and_(Job.status == "failed", Job.finished_at < now - FAILED_JOBS),
        MeldingProbleem: and_(
            MeldingProbleem.open.is_(False), MeldingProbleem.last_at < now - PROBLEMS
        ),
        TransferLog: TransferLog.at < now - TRANSFERS,
        FindCommand: FindCommand.created_at < now - COMMANDS,
    }
    gone: dict[str, int] = {}
    async with async_sessionmaker(get_engine(settings), expire_on_commit=False)() as session:
        for model, where in rules.items():
            gone[model.__tablename__] = await _delete(session, model, where)
        gone["dav_object"] = await _tombstones(session, now)
    return {name: n for name, n in gone.items() if n}


async def _housekeeping(settings: Settings) -> None:
    if gone := await run(settings):
        log.info("cleaned up: %s", ", ".join(f"{name} {n}" for name, n in gone.items()))


jobs.housekeeping("retention", _housekeeping, jobs.HOUSEKEEPING)
