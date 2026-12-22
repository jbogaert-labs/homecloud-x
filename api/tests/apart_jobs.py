"""Functions for test_apart.py, run in the separate process."""

import os
import time


class No(ValueError):
    code = "nope"

    def __init__(self, about: str):
        self.about = about


def double(d: dict[str, int]) -> dict[str, int]:
    return {k: v * 2 for k, v in d.items()}


def refuse(about: str) -> None:
    raise No(about)


def spin() -> None:
    while True:
        pass


def sleep() -> None:
    time.sleep(30)


def eat() -> int:
    return len(bytearray(2 << 30))


def crash() -> None:
    os._exit(9)


def env() -> list[str]:
    return sorted(k for k in os.environ if k != "LC_CTYPE")
