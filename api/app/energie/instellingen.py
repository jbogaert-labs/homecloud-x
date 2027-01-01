"""What the admin chose for Energy (setting `energie:config`): which sensor of Home Assistant
plays which part, and how old a reading may be.

The parts:

- `afname_vermogen`, `injectie_vermogen`, `zon_vermogen`: power now (W, kW). Without a sensor for
  injection, a negative `afname_vermogen` counts as injection (one sensor for the net flow).
- `afname_teller`, `injectie_teller`, `zon_teller`: counters (kWh, Wh) for the history. A meter
  with a day and a night counter has `afname_teller` (day) and `afname_teller_nacht`, and the same
  for injection.
- `kwartier`: the average of the running quarter hour, and `maandpiek`: the highest quarter of
  this month, both as the meter reports them (kW).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app import settingstore
from app.energie import ha
from app.models import Setting

KEY = "energie:config"
# part → what the sensor has to measure
ROLES: dict[str, str] = {
    "afname_vermogen": "vermogen",
    "injectie_vermogen": "vermogen",
    "zon_vermogen": "vermogen",
    "kwartier": "vermogen",
    "maandpiek": "vermogen",
    "afname_teller": "energie",
    "afname_teller_nacht": "energie",
    "injectie_teller": "energie",
    "injectie_teller_nacht": "energie",
    "zon_teller": "energie",
}
# The parts of the picture of now
NOW = ("afname_vermogen", "injectie_vermogen", "zon_vermogen")
# The parts a digital meter delivers together, and those of the inverter
METER = tuple(r for r in ROLES if not r.startswith("zon_"))
SOLAR = ("zon_vermogen", "zon_teller")
MAX_AGE = (30, 3600)
DEFAULT_MAX_AGE = 300


def clean(raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    chosen = raw.get("sensoren") if isinstance(raw.get("sensoren"), dict) else {}
    sensors = {
        role: chosen[role]
        for role in ROLES
        if isinstance(chosen.get(role), str) and ha.ENTITY.match(chosen[role])
    }
    age = ha.number(raw.get("max_leeftijd_s"))
    return {
        "sensoren": sensors,
        "max_leeftijd_s": int(min(max(age, MAX_AGE[0]), MAX_AGE[1]))
        if age is not None
        else DEFAULT_MAX_AGE,
        # The sensors of import, injection and the peaks come from one meter: a value that stays
        # the same counts as current while another sensor of that meter still changes
        "zelfde_meter": raw.get("zelfde_meter") is not False,
        # An inverter without sun reports nothing, or 0 W for hours: count that as 0 W, and say so
        "zon_stil_is_nul": raw.get("zon_stil_is_nul") is True,
    }


async def read(session: AsyncSession) -> dict[str, Any]:
    row = await session.get(Setting, KEY, populate_existing=True)
    return clean(row.value if row is not None else None)


async def save(session: AsyncSession, raw: Any) -> dict[str, Any]:
    cfg = clean(raw)
    await settingstore.put(session, KEY, cfg)
    await session.commit()
    return cfg
