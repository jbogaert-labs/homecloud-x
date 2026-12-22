"""Websites volgen (plugin `websites`, docs/websites.md; vervangt changedetection.io).

Een gebruiker volgt websites. De server haalt elke website om de zoveel minuten op, maakt er
tekst van (app/websites_text.py: de hele pagina of alleen een deel via een CSS-selector of
XPath) en bewaart een snapshot als die tekst anders is dan de vorige. Bij een wijziging: een
melding (soort "website"; met de plugins ntfy en mail ook daar) en een live gebeurtenis.

- Tabellen web_watch en web_snapshot (migratie 0046). Per website hoogstens KEEP snapshots.
- De taak `loop` (alleen als de plugin aan staat) kijkt elke ROUND_S seconden welke websites aan
  de beurt zijn. In het cluster draait ze op elke node: een website wordt eerst "geclaimd" (een
  UPDATE op next_check_at met de oude waarde in de WHERE), zodat er maar één node ophaalt.
- API-sleutel per gebruiker (setting "websites_keys": sha256 om te zoeken, de sleutel zelf
  versleuteld om hem op de pagina voor de Chrome-extensie te tonen). Alleen voor de routes onder
  /websites/api/v1/ (compatibel met de extensie van changedetection.io).
- kind "product" (app/websites_product.py): prijs en voorraad in plaats van de tekst.
- browser: de pagina komt uit de paginabrowser (app/websites_browser.py), met stappen.
- rules: alleen een melding als er iets bepaalds veranderde (wants).
- Plugin-optie `alleen_internet`: dan weigert de server adressen in het eigen netwerk (ook na
  een doorverwijzing).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import apart, events, netguard, notify, websites_browser
from app import websites_product as wp
from app import websites_text as wt
from app.config import Settings
from app.db import get_engine
from app.media.providers.secrets import seal, unseal
from app.models import Setting, User, WebSnapshot, WebWatch

log = logging.getLogger("platform.websites")
PLUGIN = "websites"
KEYS = "websites_keys"
ROUND_S = 20.0
PER_ROUND = 20
PARALLEL = 4
TIMEOUT = 30.0
MAX_BYTES = 5 * 1024 * 1024
MAX_TEXT = 1024 * 1024
KEEP = 100
KEEP_SHOTS = 10
KINDS = ("text", "product")
MAX_HEADERS = 20
MAX_STEPS = 20
MAX_IMPORT = 20 * 1024 * 1024
HEADER_NAME = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]{1,100}")
# Deze bepaalt de verbinding zelf
OWN_HEADERS = {"host", "content-length", "transfer-encoding", "connection", "upgrade", "te"}
MAX_WATCHES = 500
MIN_INTERVAL = 5
MAX_INTERVAL = 7 * 24 * 60
DEFAULT_INTERVAL = 60
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0 Safari/537.36"
)
URL = re.compile(r"^https?://[^\s/]+[^\s]*$", re.IGNORECASE)


class WatchError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def now() -> datetime:
    return datetime.now(UTC)


def aware(at: datetime | None) -> datetime | None:
    """SQLite geeft tijden zonder tijdzone terug; ze zijn UTC."""
    if at is not None and at.tzinfo is None:
        return at.replace(tzinfo=UTC)
    return at


def clean_url(url: str) -> str:
    url = (url or "").strip()
    if not URL.match(url) or len(url) > 2000:
        raise WatchError("url")
    return url


def clean_interval(minutes: int | None) -> int:
    if minutes is None:
        return DEFAULT_INTERVAL
    return max(MIN_INTERVAL, min(MAX_INTERVAL, int(minutes)))


def check_filter(text: str) -> str:
    text = (text or "").strip()[:1000]
    try:
        wt.compile_filter(text)
    except wt.FilterError as e:
        raise WatchError("filter") from e
    return text


def clean_headers(headers: dict[str, str] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, value in (headers or {}).items():
        name, value = str(name).strip(), str(value).strip()
        printable = all(c == "\t" or 32 <= ord(c) < 127 for c in value)
        if not HEADER_NAME.fullmatch(name) or name.lower() in OWN_HEADERS or not printable:
            raise WatchError("headers")
        out[name] = value[:4000]
    if len(out) > MAX_HEADERS:
        raise WatchError("headers")
    return out


def clean_steps(steps: list[dict[str, Any]] | None) -> list[dict[str, str]]:
    out = []
    for step in steps or []:
        kind = str(step.get("do") or "")
        selector, text = str(step.get("selector") or "").strip(), str(step.get("text") or "")
        needs = kind in ("click", "type")
        seconds = wp.number(text) if kind == "wait" and not selector else 0
        if kind not in websites_browser.STEP_KINDS or (needs and not selector) or seconds is None:
            raise WatchError("steps")
        out.append({"do": kind, "selector": selector[:500], "text": text[:500]})
    if len(out) > MAX_STEPS:
        raise WatchError("steps")
    return out


RULES: dict[str, Any] = {"words": "", "gone": "", "below": None, "above": None, "stock": False}


def clean_rules(data: dict[str, Any]) -> dict[str, Any] | None:
    """De voorwaarden voor een melding; None: bij elke wijziging."""
    out = {
        "words": str(data.get("words") or "").strip()[:2000],
        "gone": str(data.get("gone") or "").strip()[:2000],
        "below": data.get("below"),
        "above": data.get("above"),
        "stock": bool(data.get("stock")),
    }
    return None if out == RULES else out


def private_of(settings: Settings, w: WebWatch) -> dict[str, Any]:
    """De eigen kopteksten en stappen (versleuteld bewaard: er kan een wachtwoord in staan)."""
    text = unseal(settings, f"websites-private:{w.id}", w.private)
    found = json.loads(text) if text else {}
    return {"headers": found.get("headers") or {}, "steps": found.get("steps") or []}


def _set_private(settings: Settings, w: WebWatch, headers: dict, steps: list) -> None:
    text = json.dumps({"headers": headers, "steps": steps})
    w.private = seal(settings, f"websites-private:{w.id}", text) if headers or steps else None


def tag_id(user_id: uuid.UUID, tag: str) -> str:
    """Een vaste uuid per label (de extensie verwacht labels met een uuid)."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"websites:{user_id}:{tag}"))


def public(settings: Settings, w: WebWatch, changes: int | None = None) -> dict[str, Any]:
    changed = aware(w.last_changed_at)
    return {
        "id": str(w.id),
        "url": w.url,
        "title": w.title,
        "tag": w.tag,
        "interval_min": w.interval_min,
        "filter": w.filter,
        "ignore": w.ignore,
        "notify": w.notify,
        "paused": w.paused,
        "created_at": aware(w.created_at).isoformat() if w.created_at else None,
        "last_checked_at": aware(w.last_checked_at).isoformat() if w.last_checked_at else None,
        "last_changed_at": changed.isoformat() if changed else None,
        "last_error": w.last_error,
        "unseen": unseen(w),
        "changes": changes,
        "kind": w.kind,
        "browser": w.browser,
        "facts": w.facts,
        **RULES,
        **(w.rules or {}),
        **private_of(settings, w),
    }


def unseen(w: WebWatch) -> bool:
    changed, seen = aware(w.last_changed_at), aware(w.seen_at)
    return bool(changed and (seen is None or seen < changed))


# --- websites -----------------------------------------------------------------------------------


def clean_kind(kind: str | None) -> str:
    return kind if kind in KINDS else "text"


async def create(
    session: AsyncSession, settings: Settings, user_id: uuid.UUID, data: dict[str, Any]
) -> WebWatch:
    count = len(
        (await session.scalars(select(WebWatch.id).where(WebWatch.user_id == user_id))).all()
    )
    if count >= MAX_WATCHES:
        raise WatchError("too_many")
    headers, steps = clean_headers(data.get("headers")), clean_steps(data.get("steps"))
    w = WebWatch(
        id=uuid.uuid4(),
        user_id=user_id,
        url=clean_url(data["url"]),
        title=(data.get("title") or "").strip()[:300],
        tag=(data.get("tag") or "").strip()[:100],
        interval_min=clean_interval(data.get("interval_min")),
        filter=check_filter(data.get("filter") or ""),
        ignore=(data.get("ignore") or "")[:5000],
        notify=bool(data.get("notify", True)),
        paused=bool(data.get("paused")),
        created_at=now(),
        next_check_at=now(),
        kind=clean_kind(data.get("kind")),
        browser=bool(data.get("browser")),
        rules=clean_rules(data),
    )
    _set_private(settings, w, headers, steps)
    session.add(w)
    await session.commit()
    return w


async def own(session: AsyncSession, user_id: uuid.UUID, watch_id: uuid.UUID) -> WebWatch:
    w = await session.get(WebWatch, watch_id)
    if w is None or w.user_id != user_id:
        raise WatchError("not_found")
    return w


async def change(
    session: AsyncSession, settings: Settings, w: WebWatch, data: dict[str, Any]
) -> WebWatch:
    """Alleen wat in data staat. None telt als "niet meegegeven", behalve bij below en above."""
    if "url" in data and data["url"] is not None:
        w.url = clean_url(data["url"])
    if data.get("title") is not None:
        w.title = data["title"].strip()[:300]
    if data.get("tag") is not None:
        w.tag = data["tag"].strip()[:100]
    if data.get("interval_min") is not None:
        w.interval_min = clean_interval(data["interval_min"])
        w.next_check_at = min(aware(w.next_check_at), now() + timedelta(minutes=w.interval_min))
    if data.get("filter") is not None:
        w.filter = check_filter(data["filter"])
    if data.get("ignore") is not None:
        w.ignore = data["ignore"][:5000]
    if data.get("notify") is not None:
        w.notify = bool(data["notify"])
    if data.get("paused") is not None:
        w.paused = bool(data["paused"])
    if data.get("kind") is not None:
        w.kind = clean_kind(data["kind"])
        w.facts = w.facts if w.kind == "product" else None
    if data.get("browser") is not None:
        w.browser = bool(data["browser"])
    if any(k in data for k in RULES):
        given = {k: v for k, v in data.items() if v is not None or k in ("below", "above")}
        w.rules = clean_rules({**RULES, **(w.rules or {}), **given})
    if data.get("headers") is not None or data.get("steps") is not None:
        old = private_of(settings, w)
        headers = old["headers"] if data.get("headers") is None else clean_headers(data["headers"])
        steps = old["steps"] if data.get("steps") is None else clean_steps(data["steps"])
        _set_private(settings, w, headers, steps)
    await session.commit()
    return w


# --- ophalen ------------------------------------------------------------------------------------


def _charset(content_type: str, head: bytes) -> str:
    m = re.search(r"charset=([\w-]+)", content_type, re.IGNORECASE)
    if not m:
        m = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", head[:4096], re.IGNORECASE)
        if m:
            return m.group(1).decode("ascii", "replace")
        return "utf-8"
    return m.group(1)


@dataclass
class Fetched:
    text: str
    ctype: str
    url: str  # het adres na de doorverwijzingen


async def fetch_page(
    url: str,
    internet_only: bool = False,
    *,
    method: str = "GET",
    content: str | None = None,
    headers: dict[str, str] | None = None,
) -> Fetched:
    """Eén pagina ophalen (ook voor de webscraper, app/scraper.py: met een eigen methode, inhoud
    en kopteksten zoals Cookie of Authorization). WatchError: unreachable, status_<n>, too_big,
    private, kind."""

    sent = {"User-Agent": USER_AGENT, "Accept-Language": "nl,en;q=0.8"}
    if content is not None and content.lstrip()[:1] in ("{", "["):
        sent["Content-Type"] = "application/json"
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT,
            follow_redirects=True,
            max_redirects=10,
            headers={**sent, **(headers or {})},
            transport=netguard.transport(not internet_only),
        ) as client:
            async with client.stream(method, url, content=content) as r:
                if r.status_code >= 400:
                    raise WatchError(f"status_{r.status_code}")
                ctype = r.headers.get("content-type", "")
                main = ctype.split(";")[0].strip().lower()
                if main and not (main.startswith("text/") or "json" in main or "xml" in main):
                    raise WatchError("kind")
                chunks: list[bytes] = []
                size = 0
                async for chunk in r.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise WatchError("too_big")
                    chunks.append(chunk)
                final = str(r.url)
    except netguard.Refused as e:
        raise WatchError("private") from e
    except httpx.HTTPError as e:
        raise WatchError("unreachable") from e
    raw = b"".join(chunks)
    charset = _charset(ctype, raw)
    try:
        return Fetched(raw.decode(charset, errors="replace"), ctype, final)
    except LookupError:
        return Fetched(raw.decode("utf-8", errors="replace"), ctype, final)


async def fetch(url: str, internet_only: bool = False) -> tuple[str, str]:
    """(inhoud als tekst, content-type). WatchError: zie fetch_page."""
    page = await fetch_page(url, internet_only)
    return page.text, page.ctype


async def load(
    url: str, internet_only: bool, *, browser: bool, headers: dict, steps: list
) -> tuple[str, str, bytes | None]:
    """(inhoud, content-type, beeld), rechtstreeks of via de paginabrowser."""
    if not browser:
        page = await fetch_page(url, internet_only, headers=headers)
        return page.text, page.ctype, None
    try:
        got = await websites_browser.render(
            url, headers=headers, steps=steps, lan=not internet_only
        )
    except websites_browser.BrowserError as e:
        raise WatchError(e.code) from e
    return got.html, "text/html", got.shot


async def read_page(
    body: str, ctype: str, flt: str, ignore: str, kind: str = "text"
) -> tuple[wt.Page, dict[str, Any] | None]:
    """De tekst van een pagina zonder de genegeerde regels, en bij een product de prijs en
    voorraad; gelezen in een eigen proces (app/apart.py). WatchError: too_slow, parse,
    filter_empty of no_product."""
    try:
        if kind == "product":
            found = await apart.call("app.websites_product:read", body, flt)
        else:
            found = await apart.call("app.websites_text:read", body, ctype, flt, ignore)
    except apart.TooSlow:
        raise WatchError("too_slow") from None
    except apart.Failed:
        raise WatchError("parse") from None
    facts = found.pop("facts", None)
    page = wt.Page(**found)
    if not page.matched:
        raise WatchError("filter_empty")
    if kind == "product" and facts is None:
        raise WatchError("no_product")
    return page, facts


def wants(
    rules: dict[str, Any] | None,
    old: tuple[str, dict[str, Any] | None],
    new: tuple[str, dict[str, Any] | None],
) -> bool:
    """Of deze wijziging een melding waard is: zonder voorwaarden altijd, anders als er één klopt.
    old en new zijn de tekst en de feiten (prijs, voorraad) van de twee versies."""
    if not rules:
        return True

    def needles(key: str) -> list[str]:
        return [n.strip().lower() for n in rules[key].splitlines() if n.strip()]

    before, after = old[0].lower(), new[0].lower()
    known = set(before.split("\n"))
    added = [line for line in after.split("\n") if line not in known]
    if any(n in line for n in needles("words") for line in added):
        return True
    if any(n in before and n not in after for n in needles("gone")):
        return True

    def value(text: str, facts: dict[str, Any] | None) -> float | None:
        return facts.get("price") if facts is not None else wp.number(text)

    was, now_ = value(*old), value(*new)
    if now_ is not None and now_ != was:
        if rules["below"] is not None and now_ <= rules["below"]:
            return True
        if rules["above"] is not None and now_ >= rules["above"]:
            return True
    return bool(
        rules["stock"] and (new[1] or {}).get("stock") and (old[1] or {}).get("stock") is False
    )


async def latest(session: AsyncSession, watch_id: uuid.UUID) -> WebSnapshot | None:
    return await session.scalar(
        select(WebSnapshot)
        .where(WebSnapshot.watch_id == watch_id)
        .order_by(WebSnapshot.at.desc())
        .limit(1)
    )


async def check(
    session: AsyncSession, settings: Settings, w: WebWatch, internet_only: bool = True
) -> bool:
    """Eén website ophalen en vergelijken. True als er een nieuwe snapshot is (ook de eerste).
    Een fout komt in last_error; de volgende ronde opnieuw."""
    at = now()
    url, flt, ignore, kind = w.url, w.filter, w.ignore, w.kind
    try:
        body, ctype, shot = await load(
            url, internet_only, browser=w.browser, **private_of(settings, w)
        )
        page, facts = await read_page(body, ctype, flt, ignore, kind)
    except WatchError as e:
        w.last_checked_at, w.last_error = at, e.code
        await session.commit()
        return False
    except Exception:  # noqa: BLE001 - een rare pagina breekt de ronde niet
        log.exception("websites: %s niet te lezen", url)
        w.last_checked_at, w.last_error = at, "parse"
        await session.commit()
        return False
    text = page.text[:MAX_TEXT]
    digest = hashlib.sha256(text.encode()).hexdigest()
    w.last_checked_at, w.last_error, w.facts = at, None, facts
    if not w.title and page.title:
        w.title = page.title
    prev = await latest(session, w.id)
    if prev is not None and prev.sha256 == digest:
        await session.commit()
        return False
    old = (prev.text, prev.facts) if prev is not None else None
    session.add(WebSnapshot(watch_id=w.id, at=at, sha256=digest, text=text, facts=facts, shot=shot))
    if old is not None:
        w.last_changed_at = at
    await session.commit()
    await _trim(session, w.id)
    if old is not None:
        events.publish([w.user_id], "websites", {"id": str(w.id)})
        if w.notify and wants(w.rules, old, (text, facts)):
            title = w.title or w.url
            if facts and facts["price"] is not None:
                title = f"{title} ({wp.money(facts['price'], facts['currency'])})"
            await notify.add(
                session,
                [w.user_id],
                "website",
                {"title": title, "url": w.url},
                link=f"/websites/edit/{w.id}",
            )
    return True


async def _trim(session: AsyncSession, watch_id: uuid.UUID) -> None:
    cutoff = await session.scalar(
        select(WebSnapshot.at)
        .where(WebSnapshot.watch_id == watch_id)
        .order_by(WebSnapshot.at.desc())
        .offset(KEEP)
        .limit(1)
    )
    if cutoff is not None:
        await session.execute(
            delete(WebSnapshot).where(WebSnapshot.watch_id == watch_id, WebSnapshot.at <= cutoff)
        )
        await session.commit()
    # Een beeld is veel groter dan de tekst: alleen de laatste houden het
    with_shot = (
        select(WebSnapshot.id)
        .where(WebSnapshot.watch_id == watch_id, WebSnapshot.shot.is_not(None))
        .order_by(WebSnapshot.at.desc())
        .offset(KEEP_SHOTS)
        .limit(KEEP)
    )
    if old := (await session.scalars(with_shot)).all():
        await session.execute(
            update(WebSnapshot)
            .where(WebSnapshot.id.in_(old))
            .values(shot=None)
            .execution_options(synchronize_session=False)
        )
        await session.commit()


async def claim(session: AsyncSession, w: WebWatch) -> bool:
    """Deze website voor deze node: next_check_at vooruit, alleen als niemand het net deed."""
    old = w.next_check_at
    new = now() + timedelta(minutes=w.interval_min)
    r = await session.execute(
        update(WebWatch)
        .where(WebWatch.id == w.id, WebWatch.next_check_at == old)
        .values(next_check_at=new)
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return r.rowcount == 1


async def due(session: AsyncSession) -> list[uuid.UUID]:
    rows = await session.scalars(
        select(WebWatch.id)
        .where(WebWatch.paused.is_(False), WebWatch.next_check_at <= now())
        .order_by(WebWatch.next_check_at)
        .limit(PER_ROUND)
    )
    return list(rows.all())


def internet_only() -> bool:
    from app import plugins

    return bool(plugins.options_of(plugins.current(), PLUGIN).get("alleen_internet", True))


def internet_only_for(role: str | None) -> bool:
    """Whether a fetch for someone with this role must stay on the internet. Only an admin may
    reach the own network, and only when the option alleen_internet is off (default on)."""
    return internet_only() or role != "admin"


async def role_of(session: AsyncSession, user_id: uuid.UUID) -> str | None:
    from app.models import User

    return await session.scalar(select(User.role).where(User.id == user_id))


async def run_round(settings: Settings) -> int:
    """Eén ronde: de websites die aan de beurt zijn. Het aantal dat gecontroleerd werd."""
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        ids = await due(session)
    if not ids:
        return 0
    gate = asyncio.Semaphore(PARALLEL)
    done = 0

    async def one(watch_id: uuid.UUID) -> None:
        nonlocal done
        async with gate, maker() as session:
            w = await session.get(WebWatch, watch_id)
            if w is None or w.paused or not await claim(session, w):
                return
            only = internet_only_for(await role_of(session, w.user_id))
            await check(session, settings, w, only)
            done += 1

    await asyncio.gather(*(one(i) for i in ids))
    return done


async def loop(settings: Settings) -> None:
    """De taak van de plugin."""
    await asyncio.sleep(5)
    while True:
        try:
            await run_round(settings)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - de volgende ronde opnieuw
            log.exception("websites: ronde mislukt")
        await asyncio.sleep(ROUND_S)


# --- overnemen uit een ander programma -----------------------------------------------------------


async def take_over(
    session: AsyncSession, settings: Settings, user_id: uuid.UUID, data: bytes
) -> dict[str, int]:
    """De websites uit een bestand (app/websites_import.py) toevoegen. Een adres dat je met
    hetzelfde filter al volgt, slaan we over. unfiltered: toegevoegd zonder het filter, omdat we
    dat niet kennen; die staan op pauze."""
    try:
        items = await apart.call("app.websites_import:read", data)
    except apart.Failed as e:
        raise WatchError("import") from e
    except apart.Refused as e:
        raise WatchError("import") from e
    rows = await session.execute(
        select(WebWatch.url, WebWatch.filter).where(WebWatch.user_id == user_id)
    )
    known = {(u, f) for u, f in rows.all()}
    out = {"added": 0, "skipped": 0, "unfiltered": 0}
    for item in items:
        lost = False
        for key, check_it in (
            ("filter", check_filter),
            ("headers", clean_headers),
            ("steps", clean_steps),
        ):
            try:
                check_it(item.get(key))
            except WatchError:
                item[key] = None
                lost = True
        if lost:
            item["paused"] = True
        if (item["url"].strip(), item.get("filter") or "") in known:
            out["skipped"] += 1
            continue
        try:
            w = await create(session, settings, user_id, item)
        except WatchError:
            out["skipped"] += 1
            continue
        known.add((w.url, w.filter))
        out["added"] += 1
        out["unfiltered"] += lost
    return out


# --- API-sleutel (Chrome-extensie) --------------------------------------------------------------


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


async def _keys(session: AsyncSession) -> tuple[Setting | None, dict[str, dict]]:
    row = await session.get(Setting, KEYS, populate_existing=True)
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    return row, {k: dict(v) for k, v in value.items() if isinstance(v, dict)}


async def api_key(
    session: AsyncSession, settings: Settings, user_id: uuid.UUID, renew: bool = False
) -> str:
    """De sleutel van deze gebruiker; de eerste keer (of met renew) een nieuwe."""
    row, everyone = await _keys(session)
    mine = everyone.get(str(user_id))
    if mine and not renew:
        key = unseal(settings, f"websites:{user_id}", mine.get("key"))
        if key:
            return key
    key = secrets.token_hex(16)
    everyone[str(user_id)] = {"hash": _hash(key), "key": seal(settings, f"websites:{user_id}", key)}
    if row is None:
        session.add(Setting(key=KEYS, value=everyone))
    else:
        row.value = everyone
    await session.commit()
    return key


async def user_by_key(session: AsyncSession, key: str) -> User | None:
    if not key or len(key) > 200:
        return None
    _, everyone = await _keys(session)
    digest = _hash(key.strip())
    for user_id, entry in everyone.items():
        if secrets.compare_digest(str(entry.get("hash") or ""), digest):
            user = await session.get(User, uuid.UUID(user_id))
            if user is None or user.disabled_at is not None or user.role == "guest":
                return None
            return user
    return None


def host_of(url: str) -> str:
    return urlsplit(url).hostname or url
