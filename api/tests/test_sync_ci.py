"""The CI job that runs Synchroniseren against a real Syncthing (.github/workflows/ci.yml,
sync-syncthing). Without a binary every test in tests/test_sync_syncthing.py is skipped and the
run stays green, which is how a Syncthing that the platform could not talk to went unnoticed.
This test reads ci.yml as text, like test_media_ci.py."""

from __future__ import annotations

import re

from tests.test_media_ci import ROOT, job

DOCKERFILE = ROOT / "api" / "tests" / "syncthing" / "Dockerfile"


def test_the_job_runs_the_tests_against_the_oldest_and_the_newest():
    text = "\n".join(job("sync-syncthing"))
    assert "syncthing: [apt, image]" in text
    assert "apt-get install -y --no-install-recommends syncthing" in text
    assert "docker build -t syncthing-under-test tests/syncthing" in text
    assert "tests/test_sync_syncthing.py" in text and "SYNCTHING_BIN=" in text
    # Skipped tests fail the job
    assert "No test was skipped" in text and "not skipped" in text


def test_the_newest_syncthing_is_pinned_and_dependabot_moves_the_pin():
    lines = [ln for ln in DOCKERFILE.read_text().splitlines() if ln.startswith("FROM ")]
    assert len(lines) == 1
    assert re.fullmatch(r"FROM syncthing/syncthing:\d+\.\d+\.\d+@sha256:[0-9a-f]{64}", lines[0])
    dependabot = (ROOT / ".github" / "dependabot.yml").read_text()
    assert "directory: /api/tests/syncthing" in dependabot
