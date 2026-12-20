"""The podcast answers the Android app reads (apps/android/.../resources/api/podcast_*.json).

The podcast routes return plain dicts (no response model), so test_app_contract.py cannot check
them through a model. This test calls the real routes and checks that every field the app's
fixtures have is in the answer, with the same JSON type, so a renamed or dropped field fails
here before it breaks the app."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from app import plugins
from app.main import app
from app.models import PodcastEpisode, PodcastFeed, User
from tests.factories import maker

pytestmark = pytest.mark.anyio

FIXTURES = Path(__file__).resolve().parents[2] / "apps/android/app/src/test/resources/api"


def _kind(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return bool
    if isinstance(value, int | float):
        return float
    return type(value)


def _shape_gaps(expected, actual, path=""):
    """Paths from `expected` that `actual` lacks, or holds with another JSON type (None in either
    one counts as any type: the fixture shows one example)."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [path or "/"]
        out = []
        for key, value in expected.items():
            if key not in actual:
                out.append(f"{path}/{key}")
            else:
                out += _shape_gaps(value, actual[key], f"{path}/{key}")
        return out
    if isinstance(expected, list):
        if not isinstance(actual, list):
            return [path]
        if expected and actual:
            return _shape_gaps(expected[0], actual[0], f"{path}/0")
        return []
    a, b = _kind(expected), _kind(actual)
    return [] if a is None or b is None or a is b else [f"{path} ({a.__name__} != {b.__name__})"]


async def _feed_with_episode(settings) -> tuple[str, str]:
    async with maker(settings)() as session:
        await plugins.store(session, "podcasts", installed=True, enabled=True)
        owner = (await session.scalars(select(User))).one()
        feed = PodcastFeed(
            owner_id=owner.id,
            url="https://podcast.example.com/feed.xml",
            title="Test Pod",
            author="Author",
            description="Hello",
            image="https://podcast.example.com/cover.jpg",
            link="https://podcast.example.com",
            auto_download=True,
            refreshed_at=datetime(2026, 12, 1, tzinfo=UTC),
        )
        session.add(feed)
        await session.flush()
        episode = PodcastEpisode(
            feed_id=feed.id,
            guid="ep-1",
            title="Ep 1",
            audio_url="https://podcast.example.com/ep1.mp3",
            mime="audio/mpeg",
            size=1000,
            duration_s=3723,
            published_at=datetime(2026, 12, 1, 10, tzinfo=UTC),
            image="https://podcast.example.com/cover.jpg",
            position_s=600,
        )
        session.add(episode)
        await session.commit()
        return str(feed.id), str(episode.id)


@pytest.fixture
def podcast_routes(settings):
    """Only the routes of the plugin, without its background task (that would fetch the feed)."""
    from app.plugins import catalog, runtime

    rt = runtime.Runtime(app, settings)
    rt._mount(catalog.by_id()["podcasts"])
    try:
        yield
    finally:
        rt._unmount("podcasts")


@pytest.mark.skipif(not FIXTURES.is_dir(), reason="the apps are not in this checkout")
@pytest.mark.usefixtures("podcast_routes")
async def test_the_podcast_answers_have_every_field_the_app_reads(client, admin, settings):
    headers, _ = admin
    feed_id, episode_id = await _feed_with_episode(settings)

    r = await client.get(f"/api/v1/podcasts/feeds/{feed_id}/episodes", headers=headers)
    assert r.status_code == 200, r.text
    fixture = json.loads((FIXTURES / "podcast_episodes.json").read_text("utf-8"))
    assert _shape_gaps(fixture, r.json()) == []

    r = await client.post(f"/api/v1/podcasts/episodes/{episode_id}/play", headers=headers)
    assert r.status_code == 200, r.text
    fixture = json.loads((FIXTURES / "podcast_play.json").read_text("utf-8"))
    assert _shape_gaps(fixture, r.json()) == []
    assert r.json()["position_s"] == 600
