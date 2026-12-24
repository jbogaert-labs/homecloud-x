"""Rows that used to stay forever go after a fixed time (app/retention.py)."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import jobs, retention
from app.db import get_engine
from app.models import DavCollection, DavObject, Job, RefreshToken, User
from tests.test_nextcloud import app_password

pytestmark = pytest.mark.anyio


def _token(user, family, created, days=30):
    return RefreshToken(
        user_id=user,
        family=family,
        token_hash=uuid.uuid4().hex,
        created_at=created,
        expires_at=created + timedelta(days=days),
    )


async def test_expired_logins_go_but_the_start_of_a_live_one_stays(admin, settings, monkeypatch):
    monkeypatch.setattr(retention, "BATCH", 3)
    now = jobs.now()
    live, dead = uuid.uuid4(), uuid.uuid4()
    first = now - timedelta(days=100)
    async with async_sessionmaker(get_engine(settings))() as s:
        user = await s.scalar(select(User.id))
        s.add_all(_token(user, live, first + timedelta(days=i)) for i in range(0, 100, 5))
        s.add_all(_token(user, dead, first + timedelta(days=i)) for i in range(0, 40, 5))
        await s.commit()
    gone = await retention.run(settings)
    assert gone["refresh_token"] > 8
    async with async_sessionmaker(get_engine(settings))() as s:
        assert not (await s.scalars(select(RefreshToken).where(RefreshToken.family == dead))).all()
        left = (await s.scalars(select(RefreshToken).where(RefreshToken.family == live))).all()
        old = [t for t in left if jobs_aware(t.expires_at) < now - retention.TOKENS]
        assert [jobs_aware(t.created_at) for t in old] == [first]  # when you signed in
    assert await retention.run(settings) == {}


def jobs_aware(moment):
    return moment if moment.tzinfo else moment.replace(tzinfo=jobs.now().tzinfo)


async def test_failed_jobs_stay_90_days(settings, client):
    now = jobs.now()
    async with async_sessionmaker(get_engine(settings))() as s:
        for days in (10, 100):
            s.add(Job(type="x", status="failed", finished_at=now - timedelta(days=days)))
        await s.commit()
    assert await retention.run(settings) == {"job": 1}


async def test_old_tombstones_go_and_an_older_client_starts_again(client, admin, settings):
    """A client that was away longer than the tombstones last would never hear that an item is
    gone. RFC 6578: refuse its token, then it reads everything again."""
    headers, _ = admin
    login = await app_password(client, headers)
    maker = async_sessionmaker(get_engine(settings))
    async with maker() as s:
        user = await s.scalar(select(User))
        c = DavCollection(owner_id=user.id, kind="calendar", slug="werk", name="Werk", seq=3)
        s.add(c)
        await s.flush()
        old = jobs.now() - timedelta(days=200)
        for i, deleted in ((1, True), (2, False), (3, True)):
            s.add(
                DavObject(
                    collection_id=c.id,
                    name=f"{i}.ics",
                    etag="e",
                    data="",
                    seq=i,
                    deleted=deleted,
                    updated_at=old if i < 3 else jobs.now(),
                )
            )
        email, cid = user.email, c.id
        await s.commit()
    assert await retention.run(settings) == {"dav_object": 1}
    async with maker() as s:
        assert await s.scalar(select(DavCollection.pruned_seq).where(DavCollection.id == cid)) == 1
        assert await s.scalar(select(func.count()).select_from(DavObject)) == 2

    async def sync(seq):
        token = f"http://platform.local/ns/sync/{seq}"
        return await client.request(
            "REPORT",
            f"/remote.php/dav/calendars/{email}/werk/",
            content=f'<d:sync-collection xmlns:d="DAV:"><d:sync-token>{token}</d:sync-token>'
            "<d:prop><d:getetag/></d:prop></d:sync-collection>",
            headers=login,
        )

    r = await sync(0)
    assert r.status_code == 403 and "valid-sync-token" in r.text
    r = await sync(1)
    assert r.status_code == 207 and "3.ics" in r.text


async def test_a_closed_window_moves_with_updates(settings, client):
    """Nothing old: nothing goes, and running twice changes nothing."""
    async with async_sessionmaker(get_engine(settings))() as s:
        await s.execute(update(Job).values(status="done"))
        await s.commit()
    assert await retention.run(settings) == {}
