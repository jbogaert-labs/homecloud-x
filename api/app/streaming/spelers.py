"""Mijn spelers (plugin streaming, docs/streaming.md): per gebruiker de links die hij als speler
op de pagina Streaming bewaarde.

Setting "streaming_spelers" = {user_id: [{id, link, title, service, kind, url, height, video}]}
(geen migratie). `link` is wat de gebruiker plakte: de Android-app opent die in de app van de
dienst; `url` is de ingebedde speler voor de web-app.
"""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Setting
from app.streaming.links import Player

KEY = "streaming_spelers"
MAX_PINS = 50
MAX_TITLE = 80


class Pin(BaseModel):
    id: str
    link: str
    title: str
    service: str
    kind: str
    url: str
    height: int
    video: bool = False


async def _all(session: AsyncSession) -> dict[str, Any]:
    row = await session.get(Setting, KEY, populate_existing=True)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


async def _store(session: AsyncSession, value: dict[str, Any]) -> None:
    row = await session.get(Setting, KEY)
    if row is None:
        session.add(Setting(key=KEY, value=value))
    else:
        row.value = value
    await session.commit()


async def load(session: AsyncSession, user_id: uuid.UUID) -> list[Pin]:
    raw = (await _all(session)).get(str(user_id))
    out: list[Pin] = []
    for item in raw if isinstance(raw, list) else []:
        try:
            out.append(Pin.model_validate(item))
        except ValueError:
            continue
    return out


async def add(
    session: AsyncSession, user_id: uuid.UUID, link: str, title: str, player: Player
) -> Pin | None:
    """Bewaart een speler bovenaan; None als er al MAX_PINS zijn. Dezelfde speler opnieuw
    schuift hem naar boven (met de nieuwe titel)."""
    value = await _all(session)
    pins = [p for p in await load(session, user_id) if p.url != player.url]
    if len(pins) >= MAX_PINS:
        return None
    pin = Pin(
        id=uuid.uuid4().hex[:12],
        link=link.strip(),
        title=title.strip()[:MAX_TITLE],
        service=player.service,
        kind=player.kind,
        url=player.url,
        height=player.height,
        video=player.video,
    )
    value[str(user_id)] = [pin.model_dump(), *(p.model_dump() for p in pins)]
    await _store(session, value)
    return pin


async def remove(session: AsyncSession, user_id: uuid.UUID, pin_id: str) -> bool:
    value = await _all(session)
    pins = await load(session, user_id)
    kept = [p for p in pins if p.id != pin_id]
    if len(kept) == len(pins):
        return False
    value[str(user_id)] = [p.model_dump() for p in kept]
    await _store(session, value)
    return True
