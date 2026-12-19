"""De hoofdkleur van foto's, voor het filter Kleur (zoals PhotoPrism): uit de thumbnail van 256 px
(<data_dir>/previews/<sha[:2]>/<sha>/256.webp), in een thread.

Opruimwerk (jobs.housekeeping, elke EVERY seconden): hooguit BATCH afbeeldingen met een klare
preview en zonder rij in blob_color krijgen er een. Een thumbnail die er (nog) niet is of niet te
lezen is, krijgt color NULL: dan probeert hij het niet opnieuw (een nieuwe preview van dezelfde
inhoud bestaat niet). Zo is een bibliotheek van 100.000 foto's in een paar uur klaar, zonder dat
het de rest ophoudt.

De kleur: van de pixels met genoeg verzadiging en licht telt de tint, gewogen; wint er een tint
met genoeg gewicht, dan is dat de kleur (bruin: oranje of rood, donker). Anders zwart, wit of
grijs op de helderheid. mono = 1 als bijna niets verzadigd is (zwart-wit).
"""

from __future__ import annotations

import colorsys
import logging
from pathlib import Path

import anyio.to_thread
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import dbdialect, jobs
from app.config import Settings
from app.db import get_engine
from app.models import Blob, BlobColor

log = logging.getLogger("platform.photo_color")

COLORS = (
    "red",
    "orange",
    "yellow",
    "green",
    "teal",
    "blue",
    "purple",
    "pink",
    "brown",
    "black",
    "white",
    "grey",
)
BATCH = 300
EVERY = 120.0
NAME = "photo_color"
# Tinten in graden: (tot en met, naam)
_HUES = ((15, "red"), (40, "orange"), (68, "yellow"), (160, "green"), (195, "teal"),
         (255, "blue"), (290, "purple"), (340, "pink"), (360, "red"))  # fmt: skip


def hue_name(degrees: float) -> str:
    for top, name in _HUES:
        if degrees <= top:
            return name
    return "red"


def classify(pixels: list[tuple[int, int, int]]) -> tuple[str | None, int]:
    """(kleur, mono) van een lijst RGB-pixels."""
    if not pixels:
        return None, 0
    weights: dict[str, float] = {}
    colorful = 0
    light = 0.0
    for r, g, b in pixels:
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        light += v
        if s > 0.25 and v > 0.2:
            colorful += 1
            name = hue_name(h * 360)
            w = s * v
            if name in ("orange", "red", "yellow") and v < 0.55 and s < 0.85:
                name = "brown"
            weights[name] = weights.get(name, 0.0) + w
    n = len(pixels)
    mono = 1 if colorful / n < 0.03 else 0
    if weights and colorful / n >= 0.12:
        best = max(weights, key=lambda k: weights[k])
        return best, mono
    mean = light / n
    if mean < 0.22:
        return "black", mono
    if mean > 0.82:
        return "white", mono
    return "grey", mono


def color_of(path: Path) -> tuple[str | None, int]:
    """De kleur van een thumbnail; (None, 0) als hij niet te lezen is."""
    try:
        from PIL import Image

        with Image.open(path) as im:
            small = im.convert("RGB").resize((48, 48))
            return classify(list(small.getdata()))
    except Exception:  # noqa: BLE001 - een kapotte thumbnail is geen fout van de app
        return None, 0


def thumb_path(settings: Settings, sha: str) -> Path:
    return Path(settings.blob_dir).parent / "previews" / sha[:2] / sha / "256.webp"


def _todo():
    return (
        Blob.mime.like("image/%"),
        Blob.preview == "ready",
        ~exists().where(BlobColor.blob_sha == Blob.sha256),
    )


async def sweep(settings: Settings) -> int:
    """Eén ronde: hooguit BATCH afbeeldingen een kleur. Geeft hoeveel."""
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        shas = list((await session.scalars(select(Blob.sha256).where(*_todo()).limit(BATCH))).all())
    if not shas:
        return 0

    def work() -> list[dict]:
        out = []
        for sha in shas:
            color, mono = color_of(thumb_path(settings, sha))
            out.append({"blob_sha": sha, "color": color, "mono": mono})
        return out

    rows = await anyio.to_thread.run_sync(work)
    async with maker() as session:
        dialect = dbdialect.of(session)
        await session.execute(dialect.insert(BlobColor).on_conflict_do_nothing(), rows)
        await session.commit()
    return len(rows)


jobs.housekeeping(NAME, sweep, EVERY)
