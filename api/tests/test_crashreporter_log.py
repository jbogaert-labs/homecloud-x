"""The crash reporter must not swallow the app's own warnings in the container log."""

from __future__ import annotations

import logging
import subprocess
import sys
import textwrap


def test_warnings_still_reach_stderr_after_install(tmp_path):
    # A fresh process: like the container, the root logger has no handler of its own
    code = textwrap.dedent(
        f"""
        import logging
        from pathlib import Path
        from app import crashreporter
        crashreporter.install(Path({str(tmp_path)!r}), "local")
        logging.getLogger("platform.media").warning("mediaworker niet bereikbaar: test")
        logging.getLogger("platform.media").info("not shown")
        """
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60
    )
    assert "mediaworker niet bereikbaar: test" in out.stderr
    assert "not shown" not in out.stderr


def test_no_second_handler_when_the_root_already_has_one(tmp_path):
    code = textwrap.dedent(
        f"""
        import logging
        from pathlib import Path
        logging.basicConfig(format="own: %(message)s")
        from app import crashreporter
        crashreporter.install(Path({str(tmp_path)!r}), "local")
        logging.getLogger("platform").warning("once")
        """
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60
    )
    assert out.stderr.count("once") == 1
    assert logging.lastResort is not None
