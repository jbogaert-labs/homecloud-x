"""Home Assistant for the Energy plugin (docs/energie.md): read-only, over its REST API.

The address and a long-lived access token are settings of the plugin (Admin → Plugins → Energy);
the token is a plugin secret, so it is sealed in the database and never goes back to the browser.
This module only ever sends GET requests: nothing in Home Assistant is changed, and no service is
called.

A reading carries a moment (`reported`) at which Home Assistant certainly had this value from the
sensor. Over the REST API that is in practice the last time the value changed: the answer also
has `last_reported`, but Home Assistant keeps the answer for a state in a cache and does not
renew it when a sensor reports the same value again (seen on 2026.2.3). So `reported` can be
earlier than the truth and never later. Whoever shows a reading decides with it whether the value
is still current (app/energie/nu.py).
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

PLUGIN = "energie"
TIMEOUT = 8.0
# Entity ids go into the path of a request: only the form Home Assistant itself uses
ENTITY = re.compile(r"^sensor\.[a-z0-9_]{1,200}$")
# Factors to W and to kWh
POWER = {"W": 1.0, "kW": 1000.0, "MW": 1_000_000.0}
ENERGY = {"Wh": 0.001, "kWh": 1.0, "MWh": 1000.0}
NO_VALUE = ("unavailable", "unknown", "none", "")
MAX_SENSORS = 2000
_transport: httpx.AsyncBaseTransport | None = None  # tests


class HaError(RuntimeError):
    """Home Assistant gave no usable answer. `code` is the error code of the API."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Reading:
    """One sensor as Home Assistant reports it now."""

    entity_id: str
    found: bool = True
    raw: str = ""
    value: float | None = None
    unit: str = ""
    name: str = ""
    device_class: str = ""
    state_class: str = ""
    # A moment at which Home Assistant certainly had this value from the sensor (see above)
    reported: datetime | None = None

    @property
    def kind(self) -> str:
        """ "vermogen" (power), "energie" (a counter) or "" for anything else."""
        if self.unit in POWER:
            return "vermogen"
        return "energie" if self.unit in ENERGY else ""


def options() -> tuple[str, str]:
    from app import plugins

    o = plugins.options_of(plugins.current(), PLUGIN)
    return str(o.get("ha_url") or "").strip().rstrip("/"), str(o.get("ha_token") or "").strip()


def configured() -> bool:
    url, token = options()
    return bool(url and token)


def _client() -> httpx.AsyncClient:
    url, token = options()
    if not url or not token:
        raise HaError(
            "energie_geen_ha",
            "Vul eerst het adres en de token van Home Assistant in (Beheer → Plugins → Energie)",
        )
    return httpx.AsyncClient(
        base_url=url,
        timeout=TIMEOUT,
        transport=_transport,
        follow_redirects=False,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    )


async def _get(client: httpx.AsyncClient, path: str, **params: Any) -> httpx.Response:
    """The only request this plugin makes: a GET."""
    try:
        r = await client.get(path, params=params or None)
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as e:
        raise HaError(
            "energie_onbereikbaar", f"Home Assistant is niet bereikbaar ({type(e).__name__})"
        ) from None
    if r.status_code in (401, 403):
        raise HaError("energie_token", "Home Assistant weigert de token")
    if r.status_code >= 400 and r.status_code != 404:
        raise HaError("energie_ha_fout", f"Home Assistant gaf een fout ({r.status_code})")
    return r


def _json(r: httpx.Response) -> Any:
    try:
        return r.json()
    except ValueError:
        raise HaError(
            "energie_ha_fout", "Home Assistant gaf een antwoord dat niet te lezen is"
        ) from None


def number(state: Any) -> float | None:
    try:
        v = float(state)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) < 1e12 else None  # no NaN, no infinity


def moment(text: Any) -> datetime | None:
    if not isinstance(text, str) or not text:
        return None
    try:
        d = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def clock(r: httpx.Response) -> datetime:
    """The time at Home Assistant when it answered (its Date header), so that the age of a
    reading does not depend on the clocks of two machines agreeing. Without it: our own."""
    now = datetime.now(UTC)
    try:
        d = parsedate_to_datetime(r.headers.get("date", ""))
    except (TypeError, ValueError):
        return now
    d = d if d.tzinfo else d.replace(tzinfo=UTC)
    # The header has whole seconds and could be a proxy's: only trust it when it is close
    return d if abs((d - now).total_seconds()) < 3600 else now


def parse(entity_id: str, s: Any) -> Reading:
    if not isinstance(s, dict):
        return Reading(entity_id, found=False)
    a = s.get("attributes") if isinstance(s.get("attributes"), dict) else {}
    raw = str(s.get("state") if s.get("state") is not None else "").strip()
    moments = [moment(s.get(k)) for k in ("last_reported", "last_updated", "last_changed")]
    return Reading(
        entity_id=entity_id,
        raw=raw[:60],
        value=None if raw.lower() in NO_VALUE else number(raw),
        unit=str(a.get("unit_of_measurement") or "")[:20],
        name=str(a.get("friendly_name") or entity_id)[:200],
        device_class=str(a.get("device_class") or "")[:40],
        state_class=str(a.get("state_class") or "")[:40],
        reported=max((m for m in moments if m is not None), default=None),
    )


async def read(entity_ids: list[str]) -> tuple[dict[str, Reading], datetime]:
    """The sensors with these ids, all at once, and the time at Home Assistant. An id Home
    Assistant does not know gives a reading with found=False."""
    ids = [e for e in dict.fromkeys(entity_ids) if ENTITY.match(e)]
    async with _client() as client:
        answers = await asyncio.gather(*(_get(client, f"/api/states/{e}") for e in ids))
    out: dict[str, Reading] = {}
    at = datetime.now(UTC)
    for entity_id, r in zip(ids, answers, strict=True):
        at = clock(r)
        out[entity_id] = (
            Reading(entity_id, found=False) if r.status_code == 404 else parse(entity_id, _json(r))
        )
    return out, at


async def sensors() -> tuple[list[Reading], datetime]:
    """Every sensor of Home Assistant that measures power or energy, by name: what the admin
    chooses from."""
    async with _client() as client:
        r = await _get(client, "/api/states")
    if r.status_code == 404:
        raise HaError("energie_ha_fout", "Dit adres is geen Home Assistant")
    states = _json(r)
    out = []
    for s in states if isinstance(states, list) else []:
        entity_id = str(s.get("entity_id") or "") if isinstance(s, dict) else ""
        if not ENTITY.match(entity_id):
            continue
        reading = parse(entity_id, s)
        if reading.kind:
            out.append(reading)
    out.sort(key=lambda x: (x.name.lower(), x.entity_id))
    return out[:MAX_SENSORS], clock(r)
