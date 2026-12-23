"""Een upload mag de schijf niet volschrijven: ook zonder quotum (quota 0 = onbeperkt) blijft er
altijd RESERVE vrij voor de database, de logs en de rest van het platform. Voor uploads die
eerst naar een tijdelijk bestand gaan (WebDAV in stukken, curl naar Overdracht)."""

from __future__ import annotations

import shutil
from pathlib import Path

RESERVE = 1024**3  # 1 GiB


def room(path: Path) -> int:
    """Hoeveel er nog bij mag op de schijf van path (zonder de reserve), in bytes."""
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return max(0, shutil.disk_usage(probe).free - RESERVE)


def limit(quota_room: int | None, path: Path, already: int = 0) -> int:
    """De grootste upload: het kleinste van wat het quotum en de schijf nog toelaten."""
    disk = room(path)
    return disk if quota_room is None else min(disk, max(0, quota_room - already))
