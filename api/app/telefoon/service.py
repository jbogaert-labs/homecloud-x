"""Telefoon koppelen (plugin telefoon): de web-app en je Android-telefoon samen, zoals KDE Connect.

- Koppelen (`register`): de app meldt zich aan met de login van de gebruiker en krijgt een eigen
  sleutel voor deze telefoon (tp_...). Alleen de sha256 ervan staat in de database. Dezelfde
  installatie opnieuw koppelen geeft een nieuwe sleutel; de oude werkt dan niet meer.
- Met die sleutel houdt de telefoon een stroom open (/device/stream). Een opdracht van de web-app
  (rinkelen, mediaknoppen, klembord, link openen, een bestand, een melding wegklikken of
  beantwoorden) gaat meteen over die stroom; is de stroom dicht, dan lukt de opdracht niet (409).
  Opdrachten staan dus nergens: wat de telefoon niet meteen kreeg, gebeurt niet.
- Meldingen: de telefoon stuurt de meldingen die hij toont (NotificationListenerService). Ze staan
  alleen in het geheugen van dit proces (`notes`) en gaan weg als de telefoon ze wegklikt, de
  stroom dicht gaat of de server herstart. Een nieuwe melding gaat als gebeurtenis
  "telefoon_melding" naar de web-app, die ze rechtsonder toont.
- Afstandsbediening (`players`): elk tabblad van de web-app (en elke app die het wil) meldt zich
  als speler met wat er speelt; een ander tabblad of de telefoon stuurt een opdracht
  ("telefoon_bediening") naar één speler. Ook alleen in het geheugen, met een levensduur.
"""

from __future__ import annotations

import hashlib
import secrets
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import events
from app.models import PhoneLink, User

PLUGIN = "telefoon"
TOKEN_PREFIX = "tp_"
# Hoeveel meldingen per telefoon (de oudste gaan eerst weg)
MAX_NOTES = 100
# Een speler die zo lang niets meldde, is weg (een tabblad meldt zich om de 25 s)
PLAYER_TTL = 70.0
MAX_PLAYERS = 30
FOLDER_DEFAULT = "Telefoon"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def bearer(header: str | None) -> str | None:
    """De sleutel uit "Authorization: Bearer tp_...", of None."""
    if not header:
        return None
    scheme, _, value = header.partition(" ")
    value = value.strip()
    if scheme.lower() != "bearer" or not value.startswith(TOKEN_PREFIX) or len(value) > 200:
        return None
    return value


async def device_for(session: AsyncSession, token: str | None) -> PhoneLink | None:
    """De telefoon van deze sleutel, als hij gekoppeld is en zijn gebruiker niet geblokkeerd."""
    if not token:
        return None
    return await session.scalar(
        select(PhoneLink)
        .join(User, User.id == PhoneLink.user_id)
        .where(PhoneLink.token_hash == hash_token(token), User.disabled_at.is_(None))
    )


def clean_name(text: str | None, fallback: str = "") -> str:
    name = " ".join((text or "").split())[:80]
    return name or fallback


def clean_text(text: Any, limit: int) -> str:
    """Eén regel tekst zonder stuurtekens, hooguit `limit` tekens."""
    if not isinstance(text, str):
        return ""
    out = "".join(c if c.isprintable() or c == "\n" else " " for c in text)
    return out.strip()[:limit]


async def register(
    session: AsyncSession,
    user_id: uuid.UUID,
    install_id: str,
    *,
    name: str,
    model: str = "",
    os: str = "",
    app_version: str = "",
) -> tuple[PhoneLink, str, bool]:
    """(telefoon, sleutel, nieuw). Een bestaande installatie houdt haar naam (die kan op het web
    gewijzigd zijn) en krijgt een nieuwe sleutel. De aanroeper commit."""
    token = new_token()
    device = await session.scalar(
        select(PhoneLink).where(PhoneLink.user_id == user_id, PhoneLink.install_id == install_id)
    )
    created = device is None
    if device is None:
        device = PhoneLink(
            user_id=user_id,
            install_id=install_id,
            name=clean_name(name, "Telefoon"),
            network="",
            notifications=False,
        )
        session.add(device)
    device.model = model[:120]
    device.os = os[:40]
    device.app_version = app_version[:20]
    device.token_hash = hash_token(token)
    device.last_seen_at = datetime.now(UTC)
    await session.flush()
    return device, token, created


def apply_state(device: PhoneLink, data: dict[str, Any]) -> None:
    """De stand van de telefoon (batterij, netwerk, ...). De aanroeper commit."""
    device.last_seen_at = datetime.now(UTC)
    if data.get("battery") is not None:
        device.battery = int(data["battery"])
    if data.get("charging") is not None:
        device.charging = bool(data["charging"])
    if data.get("network") is not None:
        device.network = str(data["network"])[:20]
    if data.get("notifications") is not None:
        device.notifications = bool(data["notifications"])
    if data.get("app_version"):
        device.app_version = str(data["app_version"])[:20]


# --- Meldingen van de telefoon (alleen in het geheugen) -----------------------------------------


class Notes:
    """Per telefoon de meldingen die hij nu toont, op sleutel (StatusBarNotification.key)."""

    def __init__(self) -> None:
        self._by_device: dict[uuid.UUID, dict[str, dict[str, Any]]] = {}

    def items(self, device_id: uuid.UUID) -> list[dict[str, Any]]:
        """Nieuwste eerst."""
        found = self._by_device.get(device_id, {})
        return sorted(found.values(), key=lambda n: n.get("at", 0), reverse=True)

    def count(self, device_id: uuid.UUID) -> int:
        return len(self._by_device.get(device_id, {}))

    def get(self, device_id: uuid.UUID, key: str) -> dict[str, Any] | None:
        return self._by_device.get(device_id, {}).get(key)

    def put(self, device_id: uuid.UUID, note: dict[str, Any]) -> bool:
        """Toevoegen of bijwerken. True als ze nieuw is of haar tekst veranderde (dan tonen)."""
        found = self._by_device.setdefault(device_id, {})
        old = found.get(note["key"])
        found[note["key"]] = note
        if len(found) > MAX_NOTES:
            oldest = sorted(found.values(), key=lambda n: n.get("at", 0))
            for n in oldest[: len(found) - MAX_NOTES]:
                found.pop(n["key"], None)
        if old is None:
            return True
        return (old.get("title"), old.get("text")) != (note.get("title"), note.get("text"))

    def replace(self, device_id: uuid.UUID, notes: list[dict[str, Any]]) -> None:
        """Alles wat de telefoon nu toont (na het verbinden): geen nieuwe meldingen tonen."""
        self._by_device[device_id] = {n["key"]: n for n in notes[-MAX_NOTES:]}

    def remove(self, device_id: uuid.UUID, key: str) -> bool:
        found = self._by_device.get(device_id)
        if not found or key not in found:
            return False
        del found[key]
        return True

    def forget(self, device_id: uuid.UUID) -> None:
        self._by_device.pop(device_id, None)


notes = Notes()

# Wat er op de telefoon speelt (de mediasessie van de telefoon), per telefoon
media: dict[uuid.UUID, dict[str, Any]] = {}


def forget(device_id: uuid.UUID) -> None:
    """Ontkoppeld of de stroom is dicht: de meldingen en wat er speelde zijn niet meer waar."""
    notes.forget(device_id)
    media.pop(device_id, None)


# --- Afstandsbediening: de spelers (alleen in het geheugen) ------------------------------------


class Players:
    """Per gebruiker de spelers (tabbladen, apps) die zich meldden, op hun id."""

    def __init__(self, clock=time.monotonic) -> None:
        self._by_user: dict[uuid.UUID, dict[str, dict[str, Any]]] = {}
        self._clock = clock

    def _prune(self, user_id: uuid.UUID) -> dict[str, dict[str, Any]]:
        found = self._by_user.get(user_id, {})
        now = self._clock()
        for sid in [s for s, p in found.items() if now - p["_seen"] > PLAYER_TTL]:
            del found[sid]
        if not found:
            self._by_user.pop(user_id, None)
        return found

    def put(self, user_id: uuid.UUID, sid: str, data: dict[str, Any]) -> bool:
        """Melden of bijwerken. True als de lijst er voor een ander anders uitziet (nieuw, andere
        naam, iets anders speelt, spelen ↔ pauze); de positie alleen telt niet."""
        found = self._prune(user_id)
        self._by_user[user_id] = found
        old = found.get(sid)
        if old is None and len(found) >= MAX_PLAYERS:
            # De speler die het langst niets meldde, maakt plaats
            stalest = min(found, key=lambda s: found[s]["_seen"])
            del found[stalest]
        found[sid] = {**data, "id": sid, "_seen": self._clock()}
        if old is None:
            return True
        keys = ("name", "kind", "status", "title", "subtitle", "page")
        return any(old.get(k) != data.get(k) for k in keys)

    def remove(self, user_id: uuid.UUID, sid: str) -> bool:
        found = self._prune(user_id)
        if sid not in found:
            return False
        del found[sid]
        if not found:
            self._by_user.pop(user_id, None)
        return True

    def get(self, user_id: uuid.UUID, sid: str) -> dict[str, Any] | None:
        return self._prune(user_id).get(sid)

    def list(self, user_id: uuid.UUID) -> list[dict[str, Any]]:
        """Wat er speelt eerst, dan de nieuwste melding."""
        found = self._prune(user_id)
        rows = sorted(
            found.values(),
            key=lambda p: (p.get("status") != "playing", -p["_seen"]),
        )
        now = self._clock()
        return [
            {**{k: v for k, v in p.items() if k != "_seen"}, "age": round(now - p["_seen"], 1)}
            for p in rows
        ]


players = Players()


def device_sid(device_id: uuid.UUID) -> str:
    """Het speler-id van de app op een gekoppelde telefoon."""
    return f"dev{device_id.hex}"


# --- Gebeurtenissen (na de commit) ---------------------------------------------------------------


def send(device_id: uuid.UUID, command: dict[str, Any]) -> bool:
    """Een opdracht over de open stroom van de telefoon. False: de stroom is dicht."""
    if events.hub.listeners(device_id) == 0:
        return False
    events.hub.publish([device_id], "opdracht", command)
    return True


def disconnect(device_id: uuid.UUID) -> None:
    """Een open stroom laten stoppen: de telefoon is ontkoppeld of verwijderd."""
    events.hub.publish([device_id], "uit", {})


def online(device_id: uuid.UUID) -> bool:
    return events.hub.listeners(device_id) > 0


def changed(user_id: uuid.UUID, device_id: uuid.UUID) -> None:
    """De pagina Telefoon van de gebruiker opnieuw laten laden."""
    events.publish([user_id], "telefoon", {"device_id": str(device_id)})


def note_posted(user_id: uuid.UUID, device: PhoneLink, note: dict[str, Any]) -> None:
    """Een nieuwe melding van de telefoon: de web-app toont ze rechtsonder."""
    events.publish(
        [user_id],
        "telefoon_melding",
        {"device_id": str(device.id), "device": device.name, "note": note},
    )


def note_removed(user_id: uuid.UUID, device_id: uuid.UUID, key: str) -> None:
    events.publish([user_id], "telefoon_melding_weg", {"device_id": str(device_id), "key": key})


def players_changed(user_id: uuid.UUID) -> None:
    events.publish([user_id], "telefoon_spelers", {})


def control(user_id: uuid.UUID, target: str, command: dict[str, Any]) -> None:
    """Een opdracht voor één speler: elk tabblad krijgt ze, alleen `target` voert ze uit."""
    events.publish([user_id], "telefoon_bediening", {"target": target, **command})
