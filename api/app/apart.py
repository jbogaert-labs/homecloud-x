"""Work on input we do not trust, in a process of its own with hard limits.

A pattern a user wrote (a regex, a nested :has), a page from the internet or an uploaded database
can keep a processor busy for hours, and a thread does not help: Python cannot stop a thread, and
a running regex holds the GIL, so the whole API waits. `call` runs one function in a separate
process with a limit on processor time, memory and total time, and a bare environment (no
settings, no secrets). Whatever happens there, the API goes on.

    out = await apart.call("app.scraper_work:extract", text, url, spec)

- The arguments go to the process with pickle (they come from us); the answer comes back as JSON,
  never pickle, so a process that was taken over cannot hand us objects.
- A ValueError with a `code` in the function comes back as Refused(code, about).
- Out of time or memory: TooSlow. Anything else that goes wrong: Failed.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import json
import logging
import os
import pickle
import resource
import signal
import sys
from pathlib import Path
from typing import Any
from weakref import WeakKeyDictionary

log = logging.getLogger(__name__)

CODE_ROOT = str(Path(__file__).resolve().parent.parent)
CHILD = "import sys; sys.path.insert(0, sys.argv[1]); from app.apart import main; main()"
CPU_S = 10
WALL_S = 30
MEMORY_MB = 1024
MAX_AT_ONCE = 4  # processes at the same time; the rest waits its turn
_NO_MEMORY = 3  # exit code of the child when the memory limit stopped it


class Failed(RuntimeError):
    """The process stopped without an answer."""


class TooSlow(Failed):
    """The work ran into the limit on time or memory."""


class Refused(ValueError):
    """The function refused its input: the code and what it is about."""

    def __init__(self, code: str, about: str = ""):
        super().__init__(code)
        self.code, self.about = code, about


_turns: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = WeakKeyDictionary()


def _turn() -> asyncio.Semaphore:
    return _turns.setdefault(asyncio.get_running_loop(), asyncio.Semaphore(MAX_AT_ONCE))


async def call(
    target: str,
    *args: Any,
    cpu_s: int = CPU_S,
    wall_s: float = WALL_S,
    memory_mb: int = MEMORY_MB,
) -> Any:
    """The answer of `module:function` for these arguments, worked out in its own process."""
    limits = json.dumps({"cpu_s": cpu_s, "memory_mb": memory_mb}).encode() + b"\n"
    # The process has another working directory
    args = tuple(a.absolute() if isinstance(a, Path) else a for a in args)
    request = await asyncio.to_thread(pickle.dumps, (target, args))
    async with _turn():
        code, out, err = await _run(limits + request, wall_s)
    if code in (-signal.SIGXCPU, -signal.SIGKILL, _NO_MEMORY):
        raise TooSlow(target)
    if code != 0:
        log.warning("%s stopped with %s: %s", target, code, err[-2000:].decode("utf-8", "replace"))
        raise Failed(target)
    answer = await asyncio.to_thread(json.loads, out)
    if "refused" in answer:
        raise Refused(*answer["refused"])
    return answer["ok"]


async def _run(request: bytes, wall_s: float) -> tuple[int, bytes, bytes]:
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-c",
        CHILD,
        CODE_ROOT,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd="/",
        env={"PATH": os.environ.get("PATH", os.defpath), "LANG": "C.UTF-8", "HOME": "/"},
        start_new_session=True,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(request), wall_s)
    except TimeoutError:
        raise TooSlow("time") from None
    finally:
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)
            await asyncio.shield(proc.wait())
    assert proc.returncode is not None
    return proc.returncode, out, err


# --- in the process -------------------------------------------------------------------------------


def _limit(what: int, value: int, extra: int = 0) -> None:
    """Never above what the process already had."""
    _soft, hard = resource.getrlimit(what)
    top = value + extra if hard == resource.RLIM_INFINITY else min(value + extra, hard)
    resource.setrlimit(what, (min(value, top), top))


def main() -> None:
    limits = json.loads(sys.stdin.buffer.readline())
    _limit(resource.RLIMIT_CPU, int(limits["cpu_s"]), extra=1)
    _limit(resource.RLIMIT_AS, int(limits["memory_mb"]) * 1024 * 1024)
    _limit(resource.RLIMIT_CORE, 0)
    with contextlib.suppress(OSError):
        os.nice(10)
    try:
        target, args = pickle.loads(sys.stdin.buffer.read())  # noqa: S301 - from our own API
        module, _, name = target.partition(":")
        try:
            answer = {"ok": getattr(importlib.import_module(module), name)(*args)}
        except ValueError as e:
            code = getattr(e, "code", None)
            if code is None:
                raise
            answer = {"refused": [str(code), str(getattr(e, "about", ""))]}
        sys.stdout.write(json.dumps(answer))
        sys.stdout.flush()
    except MemoryError:
        os._exit(_NO_MEMORY)
