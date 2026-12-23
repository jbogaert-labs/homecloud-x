"""Wachtwoord raden over veel IP's afremmen (BACKLOG punt 3).

Inloggen had alleen een limiet per IP (login_limiter). Wie vanaf veel adressen één account
probeert, komt daar onderdoor. Daarom ook een teller per account, in de database (een herstart of
failover wist hem niet):

- Na `FREE` foute wachtwoorden op rij is het account op slot: eerst 1 minuut, dan 2, 4, ... tot
  hooguit `MAX_LOCK`. Een goed wachtwoord zet de teller op nul.
- Op slot geldt ook het juiste wachtwoord niet, en het antwoord is altijd hetzelfde als bij een
  fout wachtwoord of een adres zonder account. Zo verraadt het slot niets: niet dat het account
  bestaat, en niet welk wachtwoord het juiste was.
- Pogingen tijdens het slot tellen mee voor het volgende slot, maar schuiven het einde van dit
  slot niet op; zo kan iemand anders je niet aan één stuk buitensluiten.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import LoginGuard, User

log = logging.getLogger("platform.auth")

FREE = 10
MAX_LOCK = timedelta(hours=1)


def lock_time(failures: int) -> timedelta:
    """Hoe lang op slot na zoveel fouten op rij (vanaf FREE)."""
    return min(timedelta(minutes=2 ** min(max(failures - FREE, 0), 10)), MAX_LOCK)


def _aware(v: datetime | None) -> datetime | None:
    return v if v is None or v.tzinfo else v.replace(tzinfo=UTC)


async def locked_until(session: AsyncSession, user: User) -> datetime | None:
    row = await session.get(LoginGuard, user.id)
    until = _aware(row.locked_until) if row is not None else None
    return until if until is not None and until > datetime.now(UTC) else None


async def failed(session: AsyncSession, user: User, ip: str) -> int:
    """Een fout wachtwoord, of een poging tijdens het slot: de teller omhoog en, vanaf FREE, op
    slot. Commit zelf."""
    now = datetime.now(UTC)
    row = await session.get(LoginGuard, user.id, with_for_update=True)
    if row is None:
        row = LoginGuard(user_id=user.id, failures=0)
        session.add(row)
    row.failures = (row.failures or 0) + 1
    row.last_ip = ip[:64]
    row.updated_at = now
    until = _aware(row.locked_until)
    if until is not None and until > now:
        log.warning("inloggen: poging voor %s tijdens het slot, vanaf %s", user.id, ip)
    elif row.failures >= FREE:
        row.locked_until = now + lock_time(row.failures)
        log.error(
            "inloggen: account %s op slot voor %d min na %d foute wachtwoorden (laatste vanaf %s)",
            user.id,
            lock_time(row.failures) // timedelta(minutes=1),
            row.failures,
            ip,
        )
    else:
        log.warning(
            "inloggen: fout wachtwoord voor %s vanaf %s (%d op rij)", user.id, ip, row.failures
        )
    await session.commit()
    return row.failures


async def succeeded(session: AsyncSession, user: User) -> None:
    """Een goed wachtwoord: de teller weer op nul (geen commit; de login commit zelf)."""
    await session.execute(
        update(LoginGuard)
        .where(LoginGuard.user_id == user.id)
        .values(failures=0, locked_until=None, updated_at=datetime.now(UTC))
        .execution_options(synchronize_session=False)
    )
