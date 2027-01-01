"""Winkelkaarten (plugin thuis-winkelkaarten, docs/winkelkaarten.md): de codetypes en welk nummer
erin past, en wat een gebruiker er voor zichzelf bij bewaart.

Een kaart is een home_item van de soort "card". Het codetype hoort bij de kaart: dezelfde cijfers
als een ander type scannen niet aan de kassa. `check` weigert daarom een nummer dat niet in zijn
codetype past (een fout controlecijfer, een oneven aantal cijfers in ITF, …); de web-app
(web/src/winkelkaarten/codes.ts) en de Android-app (kaarten/Codes.kt) hebben dezelfde regels.

Favorieten, laatst gebruikt en de kaart per boodschappenlijst zijn van wie kijkt, niet van de
kaart: twee huisgenoten met dezelfde gedeelde kaart hebben elk hun eigen. Ze staan in één rij
`setting` per gebruiker; die gaat weg met de gebruiker (userdelete._drop_settings)."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app import settingstore
from app.models import Setting

CODES = ("ean13", "ean8", "code128", "code39", "itf", "qr", "aztec", "pdf417", "datamatrix")
# Zoveel tekens passen in elk type ruim en blijven leesbaar op een telefoonscherm
MAX_1D = 80
MAX_2D = 1000
MAX_LISTS = 200

COLOR = re.compile(r"^#[0-9a-f]{6}$")


def ean_check(digits: str) -> int:
    """Het controlecijfer van een EAN zonder zijn laatste cijfer."""
    total = sum(int(c) * (3 if k % 2 == 0 else 1) for k, c in enumerate(reversed(digits)))
    return (10 - total % 10) % 10


def _ean(s: str, length: int) -> bool:
    return len(s) == length and bool(re.fullmatch(r"[0-9]+", s)) and ean_check(s[:-1]) == int(s[-1])


def normal(code: str, number: str) -> str:
    """Het nummer zoals het in de code staat; ValueError met de reden als het niet past. Spaties en
    streepjes in een cijfercode zijn opmaak, en een UPC-A (12 cijfers) is een EAN-13 met een 0
    ervoor (dezelfde streepjes)."""
    if code not in CODES:
        raise ValueError("kaart_type")
    if code in ("ean13", "ean8", "itf"):
        s = re.sub(r"[\s-]", "", number)
        if code == "ean13" and _ean(s, 12):
            s = f"0{s}"
        if not re.fullmatch(r"[0-9]+", s):
            raise ValueError("kaart_cijfers")
        if code == "itf":
            if len(s) % 2 or not 6 <= len(s) <= MAX_1D:
                raise ValueError("kaart_itf")
            return s
        length = 13 if code == "ean13" else 8
        if len(s) != length:
            raise ValueError("kaart_lengte")
        if not _ean(s, length):
            raise ValueError("kaart_controle")
        return s
    if code in ("code39", "code128"):
        s = number.strip()
        if not s:
            raise ValueError("kaart_leeg")
        if len(s) > MAX_1D:
            raise ValueError("kaart_lang")
        allowed = r"[0-9A-Z .$/+%-]+" if code == "code39" else r"[ -~]+"
        if not re.fullmatch(allowed, s):
            raise ValueError("kaart_tekens")
        return s
    if not number.strip():
        raise ValueError("kaart_leeg")
    if len(number) > MAX_2D:
        raise ValueError("kaart_lang")
    # PostgreSQL bewaart geen NUL, en een losse helft van een paar is geen tekst
    if "\x00" in number or re.search(r"[\ud800-\udfff]", number):
        raise ValueError("kaart_tekens")
    return number


_TEXT = {
    "kaart_type": "Onbekend codetype",
    "kaart_cijfers": "Dit codetype bestaat alleen uit cijfers",
    "kaart_itf": "ITF heeft een even aantal cijfers nodig, minstens 6",
    "kaart_lengte": "Het aantal cijfers klopt niet voor dit codetype",
    "kaart_controle": "Het controlecijfer klopt niet: kijk het nummer na",
    "kaart_leeg": "Vul het nummer van de kaart in",
    "kaart_lang": "Dit nummer is te lang voor dit codetype",
    "kaart_tekens": "Dit nummer heeft tekens die niet in dit codetype passen",
    "kaart_kleur": "Onbekende kleur",
}


def check(data: dict[str, Any]) -> dict[str, Any]:
    """De velden van een hele kaart, nagekeken (kinds.Kind.check)."""
    from app.thuis.kinds import Invalid

    out = dict(data)
    try:
        out["nummer"] = normal(str(out.get("codetype") or ""), str(out.get("nummer") or ""))
        if out.get("kleur"):
            out["kleur"] = str(out["kleur"]).lower()
            if not COLOR.fullmatch(out["kleur"]):
                raise ValueError("kaart_kleur")
    except ValueError as e:
        code = str(e)
        raise Invalid(_TEXT[code], code) from None
    return out


# --- per gebruiker --------------------------------------------------------------------------


def key(user_id: uuid.UUID) -> str:
    return f"winkelkaarten:{user_id}"


async def own_state(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """{"fav": [id], "used": {id: tijd}, "lists": {lijst: kaart of ""}}"""
    row = await session.get(Setting, key(user_id))
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    return {
        "fav": [str(x) for x in value.get("fav") or []],
        "used": dict(value.get("used") or {}),
        "lists": dict(value.get("lists") or {}),
    }


async def put_state(session: AsyncSession, user_id: uuid.UUID, state: dict[str, Any]) -> None:
    """Commit niet."""
    await settingstore.put(session, key(user_id), state)


def set_favorite(state: dict[str, Any], card: str, on: bool) -> None:
    fav = [x for x in state["fav"] if x != card]
    state["fav"] = [*fav, card] if on else fav


def set_used(state: dict[str, Any], card: str, at: datetime | None) -> None:
    """De laatste keer telt: een melding die later binnenkomt (een toestel zonder internet) zet
    de klok niet terug, en nooit in de toekomst."""
    now = datetime.now(UTC)
    when = at or now
    when = when if when.tzinfo is not None else when.replace(tzinfo=UTC)
    text = min(when, now).astimezone(UTC).isoformat(timespec="seconds")
    state["used"][card] = max(text, str(state["used"].get(card) or ""))


def set_list(state: dict[str, Any], list_id: str, card: str | None) -> None:
    """De kaart bij een boodschappenlijst: een id, "" (geen kaart) of None (weer automatisch)."""
    lists = {k: v for k, v in state["lists"].items() if k != list_id}
    if card is not None:
        lists[list_id] = card
    state["lists"] = dict(list(lists.items())[-MAX_LISTS:])


def prune(state: dict[str, Any], known: set[str]) -> bool:
    """Wat bij een kaart hoort die er niet meer is, weg; True als er iets wegging."""
    before = (len(state["fav"]), len(state["used"]), len(state["lists"]))
    state["fav"] = [x for x in state["fav"] if x in known]
    state["used"] = {k: v for k, v in state["used"].items() if k in known}
    state["lists"] = {k: v for k, v in state["lists"].items() if not v or v in known}
    return before != (len(state["fav"]), len(state["used"]), len(state["lists"]))
