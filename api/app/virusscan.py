"""Virusscan (plugin `virusscan`, standaard uit): nieuwe bestanden op de achtergrond laten
nakijken door ClamAV (clamd, een eigen container: infra/single/compose.virusscan.yaml).

Niets hiervan zit in het uploadpad (richtlijn 5): een upload is klaar zoals altijd, en deze
lus loopt erachteraan. Elke ronde (één node tegelijk, app.singleton) neemt hij de volgende
blobs op volgorde van created_at, stuurt hun inhoud via het INSTREAM-protocol naar clamd en
schuift de cursor op. Blob = inhoud: dezelfde inhoud wordt maar één keer gescand.

Gevonden: elk bestand met die inhoud gaat naar de prullenbak van de eigenaar (optie
"quarantaine", standaard aan; terugzetten kan, de beheerder beslist) en de eigenaar en alle
beheerders krijgen een melding "virus". De stand (cursor, tellingen, de laatste vondsten,
of clamd bereikbaar is) staat in de setting "virusscan"; GET /api/v1/admin/virusscan toont hem.
De uitslag per inhoud (schoon, besmet, te groot, fout) staat in virus_result (0044): Bestanden
toont hem per bestand, en scan_now() scant één inhoud op aanvraag (rechtsklik, Virusscan).

Is clamd niet bereikbaar, dan blijft de cursor staan en probeert de volgende ronde opnieuw:
er wordt niets overgeslagen. Inhoud groter dan de optie max_mb wordt niet gescand (geteld als
"te groot"); weigert clamd een inhoud omdat hij groter is dan zijn eigen grens
(StreamMaxLength), dan is dat ook "te groot" (signature "clamd"): blijvend, nooit opnieuw.

Een andere fout bij een inhoud terwijl clamd wel antwoordt (een verbinding die breekt terwijl
clamd herstart, een time-out, een ontbrekend bestand) is "fout" met de reden, en wordt later
vanzelf opnieuw geprobeerd: na 5 minuten, dan telkens dubbel zo lang, hooguit een dag tussen
twee pogingen (retry_at, 0084). Na MAX_ATTEMPTS pogingen geeft de scan het op; de reden blijft
zichtbaar in Bestanden.

Bij de eerste keer aanzetten begint de cursor bij nu, tenzij de optie "bestaande" aan staat:
dan wordt alles van vroeger ook nagekeken.
"""

from __future__ import annotations

import asyncio
import logging
import struct
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import notify, plugins, singleton
from app.config import Settings
from app.db import get_engine
from app.models import Blob, Node, Setting, User, VirusResult
from app.storage import BlobStore

log = logging.getLogger("platform.virusscan")

PLUGIN = "virusscan"
KEY = "virusscan"
EVERY_S = 30.0
BATCH = 25
CHUNK = 1 << 16
KEEP_FOUND = 200
TIMEOUT_S = 120.0
# Een fout opnieuw proberen: na RETRY_FIRST_S, dan telkens dubbel, hooguit RETRY_MAX_S
RETRY_FIRST_S = 300
RETRY_MAX_S = 24 * 3600
MAX_ATTEMPTS = 8
# De reden (signature) als het bestand van een inhoud niet op schijf staat
MISSING = "missing"
# De reden van "te_groot" als clamd zelf de inhoud te groot vond (StreamMaxLength)
CLAMD_LIMIT = "clamd"


class ClamdError(Exception):
    """clamd is er niet of antwoordt niet zoals verwacht."""


def _opts(state: dict[str, dict[str, Any]]) -> dict[str, Any]:
    o = plugins.options_of(state, PLUGIN)
    try:
        port = int(o.get("port") or 3310)
    except (TypeError, ValueError):
        port = 3310
    try:
        max_mb = max(1, int(o.get("max_mb") or 100))
    except (TypeError, ValueError):
        max_mb = 100
    return {
        "host": str(o.get("host") or "clamav").strip(),
        "port": port,
        "max_bytes": max_mb * 1024 * 1024,
        "quarantine": bool(o.get("quarantine", True)),
        "existing": bool(o.get("existing", False)),
    }


async def _talk(host: str, port: int, command: bytes, path: Path | None = None) -> str:
    """Eén opdracht aan clamd (z-variant: antwoord eindigt op NUL). Met path: INSTREAM."""
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 10)
    except (OSError, TimeoutError) as exc:
        # Zonder taal (de oorzaak komt in een Nederlandse én een Engelse zin): adres en fout.
        # "Name or service not known" = er draait geen container clamav (VIRUSSCAN niet aan).
        raise ClamdError(f"{host}:{port}: {exc or type(exc).__name__}") from exc
    try:
        writer.write(b"z" + command + b"\0")
        if path is not None:
            with path.open("rb") as f:
                while chunk := await asyncio.to_thread(f.read, CHUNK):
                    writer.write(struct.pack("!L", len(chunk)) + chunk)
                    await writer.drain()
            writer.write(struct.pack("!L", 0))
        await writer.drain()
        answer = await asyncio.wait_for(reader.readuntil(b"\0"), TIMEOUT_S)
    except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError) as e:
        raise ClamdError(f"{host}:{port}: {type(e).__name__}") from e
    finally:
        writer.close()
    return answer.rstrip(b"\0").decode("utf-8", "replace").strip()


async def ping(host: str, port: int) -> bool:
    try:
        return await _talk(host, port, b"PING") == "PONG"
    except ClamdError:
        return False


async def scan_file(host: str, port: int, path: Path) -> str | None:
    """None = schoon, anders de naam van wat clamd vond. ClamdError bij een fout."""
    answer = await _talk(host, port, b"INSTREAM", path)
    # "stream: OK", "stream: Eicar-Test-Signature FOUND", "INSTREAM size limit exceeded. ERROR"
    if answer.endswith(" OK"):
        return None
    if answer.endswith(" FOUND"):
        return answer.removeprefix("stream:").removesuffix("FOUND").strip() or "onbekend"
    raise ClamdError(answer[:200])


async def _state(session: AsyncSession) -> dict[str, Any]:
    row = await session.get(Setting, KEY, populate_existing=True)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


async def _save(session: AsyncSession, value: dict[str, Any]) -> None:
    row = await session.get(Setting, KEY)
    if row is None:
        session.add(Setting(key=KEY, value=value))
    else:
        row.value = dict(value)
    await session.commit()


async def _found(
    session: AsyncSession, sha: str, signature: str, quarantine: bool
) -> list[dict[str, str]]:
    """Wat er met een besmette inhoud gebeurt: bestanden naar de prullenbak, meldingen."""
    from app.routers import files as files_router

    nodes = (
        await session.scalars(
            select(Node).where(Node.blob_id == sha, Node.kind == "file", Node.deleted_at.is_(None))
        )
    ).all()
    out = [{"id": str(n.id), "name": n.name, "owner": str(n.owner_id)} for n in nodes]
    if quarantine and nodes:
        now = datetime.now(UTC)
        for n in nodes:
            n.deleted_at = now
        await session.commit()
        for n in nodes:
            try:
                await files_router.notify(session, n, "node.deleted")
            except Exception:  # noqa: BLE001 - de boom bijwerken is een extraatje
                log.exception("virusscan: melding aan open apps mislukt")
    admins = (
        await session.scalars(
            select(User.id).where(User.role == "admin", User.disabled_at.is_(None))
        )
    ).all()
    for n in nodes or [None]:
        to = set(admins) | ({n.owner_id} if n is not None else set())
        params = {"name": n.name if n else sha[:12], "virus": signature, "moved": quarantine}
        await notify.add(session, to, "virus", params, "/prullenbak" if quarantine else None)
    return out


async def record(
    session: AsyncSession,
    sha: str,
    status: str,
    signature: str | None = None,
    *,
    attempts: int = 0,
    retry_at: datetime | None = None,
) -> None:
    """De uitslag van een inhoud bewaren (de vorige vervangen); commit."""
    row = await session.get(VirusResult, sha)
    if row is None:
        session.add(
            VirusResult(
                blob_sha=sha,
                status=status,
                signature=signature,
                attempts=attempts,
                retry_at=retry_at,
            )
        )
    else:
        row.status, row.signature, row.scanned_at = status, signature, datetime.now(UTC)
        row.attempts, row.retry_at = attempts, retry_at
    await session.commit()


def _reason(exc: ClamdError, opts: dict[str, Any]) -> str:
    """De reden zonder het adres van clamd (die zien ook gewone gebruikers)."""
    return str(exc).removeprefix(f"{opts['host']}:{opts['port']}: ").strip()


def retry_wait(attempts: int) -> timedelta:
    """Hoe lang na de zoveelste mislukte poging de volgende komt."""
    return timedelta(seconds=min(RETRY_MAX_S, RETRY_FIRST_S * 2 ** max(0, attempts - 1)))


def _too_big(reason: str) -> bool:
    """clamd weigert de inhoud om zijn eigen grootte-grens: "INSTREAM size limit exceeded"."""
    return "size limit" in reason.lower()


async def failed(session: AsyncSession, sha: str, reason: str) -> None:
    """Een inhoud kon niet gescand worden terwijl clamd wel antwoordt. Te groot voor clamd:
    blijvend te_groot. Anders fout met de reden, en een volgende poging later (oplopend), tot
    MAX_ATTEMPTS: dan geeft de scan het op (retry_at leeg)."""
    if _too_big(reason):
        await record(session, sha, "te_groot", CLAMD_LIMIT)
        return
    row = await session.get(VirusResult, sha, populate_existing=True)
    attempts = (row.attempts if row is not None and row.status == "fout" else 0) + 1
    retry_at = datetime.now(UTC) + retry_wait(attempts) if attempts < MAX_ATTEMPTS else None
    await record(session, sha, "fout", reason[:200] or "?", attempts=attempts, retry_at=retry_at)


async def scan_now(session: AsyncSession, settings: Settings, sha: str, size: int) -> VirusResult:
    """Eén inhoud nu scannen (op aanvraag). Besmet: zoals in de ronde (prullenbak, meldingen).
    ClamdError als clamd niet bereikbaar is."""
    opts = _opts(await plugins.read(session))
    await session.commit()  # niets openhouden tijdens het scannen
    if size > opts["max_bytes"]:
        await record(session, sha, "te_groot")
    else:
        path = BlobStore(settings.blob_dir).path(sha)
        try:
            if not path.exists():
                await failed(session, sha, MISSING)
                signature = None
            else:
                signature = await scan_file(opts["host"], opts["port"], path)
        except ClamdError as exc:
            if not await ping(opts["host"], opts["port"]):
                raise
            await failed(session, sha, _reason(exc, opts))
        else:
            if signature:
                log.warning("virusscan (op aanvraag): %s in blob %s", signature, sha)
                await record(session, sha, "besmet", signature[:200])
                await _found(session, sha, signature, opts["quarantine"])
            elif path.exists():
                await record(session, sha, "schoon")
    row = await session.get(VirusResult, sha, populate_existing=True)
    assert row is not None
    return row


async def run_once(settings: Settings) -> int:
    """Eén ronde; geeft hoeveel inhoud er gescand is."""
    async with singleton.once(settings, "virusscan") as mine:
        if not mine:
            return 0
        maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
        async with maker() as session:
            return await _round(session, settings)


async def _scan_blob(
    session: AsyncSession,
    opts: dict[str, Any],
    blobs: BlobStore,
    st: dict[str, Any],
    sha: str,
    size: int,
) -> bool:
    """Eén inhoud scannen en de uitslag bewaren. False: clamd is niet bereikbaar (niets
    bewaard, later opnieuw)."""
    try:
        if size > opts["max_bytes"]:
            st["too_big"] = int(st.get("too_big", 0)) + 1
            await record(session, sha, "te_groot")
            return True
        path = blobs.path(sha)
        if not path.exists():
            st["missing"] = int(st.get("missing", 0)) + 1
            await failed(session, sha, MISSING)
            return True
        signature = await scan_file(opts["host"], opts["port"], path)
    except ClamdError as exc:
        if not await ping(opts["host"], opts["port"]):
            st["clamd"] = "onbereikbaar"
            st["error"] = str(exc)[:300]
            log.warning("virusscan: %s", exc)
            return False
        # clamd leeft maar scant deze inhoud niet: de reden bewaren (te groot voor clamd is
        # blijvend, de rest komt later opnieuw) en verder, anders blijft de cursor hier staan
        log.warning("virusscan: blob %s niet gescand: %s", sha, exc)
        st["errors"] = int(st.get("errors", 0)) + 1
        await failed(session, sha, _reason(exc, opts))
        return True
    st["scanned"] = int(st.get("scanned", 0)) + 1
    await record(session, sha, "besmet" if signature else "schoon", (signature or "")[:200] or None)
    if signature:
        log.warning("virusscan: %s in blob %s", signature, sha)
        files = await _found(session, sha, signature, opts["quarantine"])
        found = list(st.get("found", []))
        found.insert(
            0,
            {
                "sha256": sha,
                "signature": signature,
                "at": datetime.now(UTC).isoformat(timespec="seconds"),
                "files": files,
                "quarantine": opts["quarantine"],
            },
        )
        st["found"] = found[:KEEP_FOUND]
        st["infected"] = int(st.get("infected", 0)) + 1
    return True


def _scanned(st: dict[str, Any]) -> None:
    st["clamd"], st["error"] = "ok", ""
    st["last_at"] = datetime.now(UTC).isoformat(timespec="seconds")


async def _round(session: AsyncSession, settings: Settings) -> int:
    opts = _opts(await plugins.read(session))
    st = await _state(session)
    if "cursor" not in st:
        st["cursor"] = (
            ["1970-01-01T00:00:00+00:00", ""]
            if opts["existing"]
            else [
                datetime.now(UTC).isoformat(),
                "",
            ]
        )
    at, last = datetime.fromisoformat(st["cursor"][0]), st["cursor"][1]
    rows = (
        await session.execute(
            select(Blob.sha256, Blob.size, Blob.created_at)
            .where(or_(Blob.created_at > at, (Blob.created_at == at) & (Blob.sha256 > last)))
            .order_by(Blob.created_at, Blob.sha256)
            .limit(BATCH)
        )
    ).all()
    # Wat eerder fout liep en nu weer aan de beurt is (oplopende wachttijd, zie failed())
    again = (
        await session.execute(
            select(VirusResult.blob_sha, Blob.size)
            .join(Blob, Blob.sha256 == VirusResult.blob_sha)
            .where(
                VirusResult.status == "fout",
                VirusResult.retry_at.is_not(None),
                VirusResult.retry_at <= datetime.now(UTC),
            )
            .order_by(VirusResult.retry_at)
            .limit(BATCH)
        )
    ).all()
    await session.commit()
    if not rows and not again:
        st["clamd"] = "ok" if await ping(opts["host"], opts["port"]) else "onbereikbaar"
        await _save(session, st)
        return 0
    blobs = BlobStore(settings.blob_dir)
    done = 0
    for sha, size, created in rows:
        if not await _scan_blob(session, opts, blobs, st, sha, size):
            await _save(session, st)
            return done
        st["cursor"] = [created.isoformat(), sha]
        _scanned(st)
        done += 1
        await _save(session, st)
    for sha, size in again:
        if not await _scan_blob(session, opts, blobs, st, sha, size):
            # clamd is weg: retry_at blijft staan, de volgende ronde probeert opnieuw
            await _save(session, st)
            return done
        _scanned(st)
        done += 1
        await _save(session, st)
    return done


async def loop(settings: Settings) -> None:
    """De taak van de plugin: scannen tot ze geannuleerd wordt (plugin uit)."""
    while True:
        try:
            n = await run_once(settings)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - één ronde mislukt: de volgende probeert opnieuw
            log.exception("virusscan: ronde mislukt")
            n = 0
        # Een volle ronde: meteen door; anders even wachten
        await asyncio.sleep(0.5 if n >= BATCH else EVERY_S)


async def status(session: AsyncSession) -> dict[str, Any]:
    st = await _state(session)
    return {
        "clamd": st.get("clamd", "onbekend"),
        "error": st.get("error", ""),
        "scanned": int(st.get("scanned", 0)),
        "infected": int(st.get("infected", 0)),
        "too_big": int(st.get("too_big", 0)),
        "errors": int(st.get("errors", 0)),
        "missing": int(st.get("missing", 0)),
        "last_at": st.get("last_at"),
        "found": st.get("found", []),
    }
