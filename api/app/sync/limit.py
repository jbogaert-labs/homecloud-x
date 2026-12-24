"""Snelheidslimiet van Synchroniseren: elke richting heeft een emmer voor alles samen en een per
apparaat (docs/synchroniseren.md)."""

from __future__ import annotations

import asyncio
import time

KIB = 1024
# Zo groot zijn de stukken waarin een bericht met een limiet gaat: klein genoeg om gelijkmatig te
# lopen, en de andere kant ziet zo ook bij een groot blok dat er iets binnenkomt
CHUNK = 16 * KIB


class Limit:
    """rate in KiB per seconde; 0 = geen limiet. Wie het eerst vraagt, gaat eerst."""

    def __init__(self, rate: int = 0) -> None:
        self.rate = rate
        self._free = 0.0

    def reserve(self, n: int) -> float:
        """Plaats voor n bytes; geeft hoelang daarna te wachten."""
        if self.rate <= 0:
            self._free = 0.0
            return 0.0
        now = time.monotonic()
        self._free = max(self._free, now) + n / (self.rate * KIB)
        return self._free - now


async def wait(limits: tuple[Limit, ...], n: int) -> None:
    seconds = max((limit.reserve(n) for limit in limits), default=0.0)
    if seconds > 0:
        await asyncio.sleep(seconds)


def limited(limits: tuple[Limit, ...]) -> bool:
    return any(limit.rate > 0 for limit in limits)
