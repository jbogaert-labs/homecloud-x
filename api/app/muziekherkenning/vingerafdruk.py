"""De Chromaprint-vingerafdruk voor AcoustID, via de mediaworker (ffmpeg, -f chromaprint).

De app start zelf geen ffmpeg (Keuze 12): de worker probet het bestand en maakt dan met
Op.FINGERPRINT (fp_format base64) de gecomprimeerde vingerafdruk van de eerste 120 seconden,
dezelfde vorm als fpcalc. AcoustID wil daarbij de duur van het hele bestand.
"""

from __future__ import annotations

import os
from pathlib import Path

SECONDS = 120  # zoals fpcalc: AcoustID vergelijkt het begin
MAX_BYTES = 64 * 1024  # 120 s base64 is ±3 KB; ruim
MIN_SECONDS = 3


class Onleesbaar(Exception):  # noqa: N818 - een uitkomst
    """Geen audio in het bestand, of te kort."""


async def fingerprint(path: Path) -> tuple[str, int]:
    """(vingerafdruk, duur in seconden). Onleesbaar zonder bruikbare audio; WorkerDown,
    WorkerBusy en andere fouten van de worker gaan door."""
    from app.media import client
    from app.media.analysis import FILE_ERRORS
    from app.media.music import audio_position
    from app.media.wire import Op
    from app.media.worker.args import FingerprintArgs, demuxer_of
    from app.render import _drain

    try:
        probe = await client.probe(path)
    except client.WorkerFailed as exc:
        if exc.code in FILE_ERRORS:
            raise Onleesbaar(exc.code) from None
        raise
    demuxer = demuxer_of(probe.container)
    if probe.state == "failed" or demuxer is None or not probe.audio_streams():
        raise Onleesbaar("geen audio")
    duration = (probe.duration_ms or 0) // 1000
    if duration < MIN_SECONDS:
        raise Onleesbaar("te kort")
    args = FingerprintArgs(
        demuxer=demuxer,  # type: ignore[arg-type]
        audio_index=audio_position(probe),
        seconds=SECONDS,
        fp_format="base64",
    )
    try:
        job, reads = await client.call(Op.FINGERPRINT, args, source=path, outputs=1)
        async with job:
            try:
                raw = await _drain(reads[0], MAX_BYTES)
            finally:
                os.close(reads[0])
            await job.result()
    except client.WorkerFailed as exc:
        if exc.code in FILE_ERRORS:
            raise Onleesbaar(exc.code) from None
        raise
    text = raw.decode("ascii", "replace").strip()
    if not text:
        raise Onleesbaar("geen vingerafdruk")
    return text, duration
