"""Meldingen op je telefoon (plugin `ntfy`, docs/ntfy.md): eigen code die praat zoals een
ntfy-server, zodat de gratis ntfy-app (Android, iOS) of een browser de meldingen van het belletje
(app/notify.py) meteen toont, ook als de web-app dicht is. Geen ntfy-server of container nodig.

Elke gebruiker krijgt een geheim onderwerp (topic): wie het kent, leest de meldingen van die
gebruiker. Het staat versleuteld in setting "ntfy_topics" ({sha256(topic): {"user", "topic"}},
geen migratie; vroeger leesbaar als {topic: user_id}, convert_stored zet dat om) en is pas
aangemaakt als de gebruiker het opvraagt in Account. Een nieuw onderwerp maakt het oude ongeldig.

Hier: onderwerpen, de tekst van een melding (zoals web/src/notify/api.ts, nl en en) en het
bericht in de vorm van ntfy (https://docs.ntfy.sh/subscribe/api/).
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app import sealbox
from app.models import Notification, Setting
from app.notify_text import _TEXT, PRIORITY, TAGS, lang_of, text  # noqa: F401 (lang_of: routers/ntfy)

KEY = "ntfy_topics"
SEAL = "ntfy topic"
PREFIX = "p"  # een onderwerp is "p" + 32 tekens: geen botsing met een ntfy-pad als "v1"


def new_topic() -> str:
    return PREFIX + secrets.token_hex(16)


async def _all(session: AsyncSession) -> tuple[Setting | None, dict[str, str]]:
    """De rij en {onderwerp: gebruiker}."""
    row = await session.get(Setting, KEY)
    stored = row.value if row is not None and isinstance(row.value, dict) else {}
    out = {}
    for key, entry in stored.items():
        if isinstance(entry, str):  # nog leesbaar bewaard
            out[key] = entry
        elif isinstance(entry, dict):
            user = str(entry.get("user") or "")
            raw = sealbox.unseal_text(SEAL, user, str(entry.get("topic") or ""))
            if raw is not None:
                out[raw.decode()] = user
    return row, out


def _hash(topic: str) -> str:
    return hashlib.sha256(topic.encode()).hexdigest()


def _sealed(topics: dict[str, str]) -> dict[str, Any]:
    return {
        _hash(t): {"user": u, "topic": sealbox.seal_text(SEAL, u, t.encode())}
        for t, u in topics.items()
    }


async def convert_stored(session: AsyncSession, *, to_sealed: bool) -> int:
    """Leesbare onderwerpen versleutelen, of alles weer leesbaar voor een downgrade."""
    row, topics = await _all(session)
    if row is None or not isinstance(row.value, dict):
        return 0
    count = sum(isinstance(v, str) == to_sealed for v in row.value.values())
    if count:
        row.value = _sealed(topics) if to_sealed else topics
        await session.commit()
    return count


async def user_of(session: AsyncSession, topic: str) -> uuid.UUID | None:
    if not topic.startswith(PREFIX) or len(topic) != 33:
        return None
    row = await session.get(Setting, KEY)
    stored = row.value if row is not None and isinstance(row.value, dict) else {}
    found = stored.get(_hash(topic)) or stored.get(topic)
    if isinstance(found, dict):
        found = found.get("user")
    return uuid.UUID(found) if found else None


async def topic_of(session: AsyncSession, user_id: uuid.UUID, *, renew: bool = False) -> str:
    """Het onderwerp van deze gebruiker; maakt er een (of bij renew een nieuw) en commit."""
    row, topics = await _all(session)
    mine = [t for t, u in topics.items() if u == str(user_id)]
    if mine and not renew:
        return mine[0]
    for old in mine:
        del topics[old]
    topic = new_topic()
    topics[topic] = str(user_id)
    if row is None:
        session.add(Setting(key=KEY, value=_sealed(topics)))
    else:
        row.value = _sealed(topics)
    await session.commit()
    return topic


async def has_topic(session: AsyncSession, user_id: uuid.UUID) -> bool:
    _, topics = await _all(session)
    return str(user_id) in topics.values()


async def forget(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Geen meldingen meer naar de telefoon: het onderwerp weg."""
    row, topics = await _all(session)
    left = {t: u for t, u in topics.items() if u != str(user_id)}
    if row is not None and left != topics:
        row.value = _sealed(left)
        await session.commit()


def message(n: Notification, topic: str, lang: str, base: str = "") -> dict[str, Any]:
    """Een melding als ntfy-bericht (event "message")."""
    key, body = text(n.kind, n.params, lang)
    out: dict[str, Any] = {
        "id": n.id.hex,
        "time": int(n.at.timestamp()),
        "event": "message",
        "topic": topic,
        "title": _TEXT[lang]["title"],
        "message": body,
        "priority": PRIORITY.get(key, PRIORITY.get(n.kind, 3)),
    }
    if tag := TAGS.get(key, TAGS.get(n.kind)):
        out["tags"] = [tag]
    if n.link and base:
        out["click"] = base.rstrip("/") + n.link
    return out


# --- doorsturen naar een eigen ntfy-server (bv. die op het relaycluster van ClusterForge) -----


def server_of(state: dict[str, dict[str, Any]]) -> tuple[str, str]:
    """(server om naar te sturen, adres voor de app van de gebruiker); leeg = niet ingesteld."""
    from app import plugins

    opts = plugins.options_of(state, "ntfy")
    server = str(opts.get("server") or "").strip().rstrip("/")
    public = str(opts.get("public_url") or "").strip().rstrip("/") or server
    return server, public


def forward(state, bind, users, kind: str, params: dict[str, Any], link: str | None):
    """Haak notification_added: de melding ook naar de ingestelde ntfy-server sturen, op het
    onderwerp van elke gebruiker die het aanzette. Zonder server: niets (None)."""
    from app import notify, plugins

    server, _ = server_of(state)
    if not server or notify.quiet(kind, params):
        return None
    opts = plugins.options_of(state, "ntfy")
    token = str(opts.get("token") or "")
    base = str(opts.get("platform_url") or "").strip().rstrip("/")
    return _forward(bind, server, token, base, list(users), kind, params, link)


async def _forward(bind, server, token, base, users, kind, params, link) -> None:
    import httpx
    from sqlalchemy import select

    from app.models import User

    async with AsyncSession(bind) as session:
        _, topics = await _all(session)
        rows = (await session.execute(select(User.id, User.locale).where(User.id.in_(users)))).all()
    by_user = {u: t for t, u in topics.items()}
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx.AsyncClient(timeout=10) as client:
        for user_id, locale in rows:
            topic = by_user.get(str(user_id))
            if not topic:
                continue
            lang = lang_of(locale)
            key, body = text(kind, params, lang)
            payload: dict[str, Any] = {
                "topic": topic,
                "title": _TEXT[lang]["title"],
                "message": body,
                "priority": PRIORITY.get(key, PRIORITY.get(kind, 3)),
            }
            if tag := TAGS.get(key, TAGS.get(kind)):
                payload["tags"] = [tag]
            if link and base:
                payload["click"] = base + link
            r = await client.post(server, json=payload, headers=headers)
            r.raise_for_status()
