"""Subscriptions while the hourly round is fetching (app/youtube/subs.py)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.models import Setting, User
from app.youtube import service, subs
from tests.factories import maker

pytestmark = pytest.mark.anyio


def _sub(channel, **extra):
    base = {"channel": channel, "title": channel, "auto": "off", "folder": None, "seen": []}
    return {**base, "sponsor": False, **extra}


async def test_a_change_during_the_round_stays(admin, settings, monkeypatch):
    """The round read the list, fetched every feed, and wrote the old list back: a channel added
    or removed in between came back or was gone."""
    folder = str(uuid.uuid4())
    async with maker(settings)() as s:
        user = await s.scalar(select(User))
        auto = {"auto": "mp3", "folder": folder}
        await subs.store(s, user, [_sub("A", **auto), _sub("gone", **auto)])
        await s.commit()
    queued = []

    async def channel(_settings, ref, n=15):
        if not queued:  # meanwhile, in another tab
            async with maker(settings)() as s:
                await subs.store(s, user, [_sub("A", **auto), _sub("B")])
                await s.commit()
        return {"id": ref, "videos": [{"id": f"{ref}-2"}, {"id": f"{ref}-1"}]}

    async def enqueue(_session, _user, video, *_args, **_kwargs):
        queued.append(video)

    monkeypatch.setattr(service, "channel", channel)
    monkeypatch.setattr(service, "enqueue", enqueue)
    assert await subs.tick(settings) == 2
    assert queued == ["A-1", "A-2"]
    async with maker(settings)() as s:
        row = await s.get(Setting, subs.key(user))
        assert [(x["channel"], x["seen"]) for x in row.value["subs"]] == [
            ("A", ["A-1", "A-2"]),
            ("B", []),
        ]
    assert await subs.tick(settings) == 0
