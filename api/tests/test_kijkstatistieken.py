"""Watch statistics (plugin kijkstatistieken; app/kijkstatistieken.py,
routers/kijkstatistieken.py)."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app import kijkstatistieken as K
from app.media import progress, sessions
from app.media.types import Plan
from app.models import Node, Notification, PlaybackState, PlayLog, User
from tests.factories import maker
from tests.test_files import new_user, put, root
from tests.test_nas_sftp import rt  # noqa: F401

pytestmark = pytest.mark.anyio
API = "/api/v1/kijkstatistieken"
START = datetime(2026, 12, 1, 20, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    sessions.reset()
    monkeypatch.setattr(progress, "current", lambda: None)
    yield
    sessions.reset()


def at(seconds: int) -> datetime:
    return START + timedelta(seconds=seconds)


def play(user_id, node_id, mode="direct", **kw) -> sessions.Session:
    s = sessions.Session(
        id=uuid.uuid4(), sid=uuid.uuid4().hex, user_id=user_id, sha="0" * 64, size=1,
        plan=Plan(mode=mode, reasons=["video_codec"] if mode == "transcode" else []),
        node_id=node_id, created_at=kw.pop("created_at", START), ip="192.0.2.7", **kw,
    )  # fmt: skip
    sessions.table().by_sid[s.sid] = s
    return s


class World:
    def __init__(self, settings):
        self.maker = maker(settings)
        self.recorder = K.Recorder(self.maker)

    async def progress(self, user_id, node_id, seconds: int, position_s: int, watched=False):
        async with self.maker() as session:
            row = await session.get(PlaybackState, (user_id, "", node_id))
            if row is None:
                row = PlaybackState(user_id=user_id, profile="", node_id=node_id)
                session.add(row)
            row.position_ms, row.duration_ms = position_s * 1000, 3_600_000
            row.watched, row.updated_at = watched, at(seconds)
            await session.commit()
        await self.recorder.round(at(seconds))

    async def rows(self) -> list[PlayLog]:
        async with self.maker() as session:
            return list(await session.scalars(select(PlayLog).order_by(PlayLog.started_at)))


@pytest.fixture
async def film(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    node = (
        await put(
            client, headers, (await root(client, headers))["folder"]["id"], "film.mkv", b"film"
        )
    ).json()
    async with maker(settings)() as session:
        user = await session.scalar(select(User.id))
        assert await session.get(Node, uuid.UUID(node["id"]))
    return user, uuid.UUID(node["id"])


async def test_a_play_counts_the_time_really_watched(settings, film):
    user, node = film
    w = World(settings)
    s = play(user, node)
    await w.progress(user, node, 20, 20)
    assert await w.rows() == []  # a wrong click is not a play
    await w.progress(user, node, 60, 60)
    # A pause of a minute, and a jump of half an hour
    await w.progress(user, node, 120, 60)
    await w.progress(user, node, 130, 1870)
    # The quality changes: a new session, the same play; the heaviest way counts
    s.closed = "gone"
    play(user, node, "transcode", created_at=at(131))
    await w.progress(user, node, 190, 1930, watched=True)
    for x in sessions.table().open():
        x.closed = "gone"
    await w.recorder.round(at(200))
    [row] = await w.rows()
    assert 120_000 <= row.played_ms <= 150_000
    assert (row.mode, row.reasons, row.watched) == ("transcode", "video_codec", True)
    assert (row.title, row.ip, row.position_ms) == ("film.mkv", "192.0.2.7", 1_930_000)
    assert not w.recorder.plays

    # Much later is another play
    play(user, node, created_at=at(4000))
    await w.progress(user, node, 4010, 10)
    await w.progress(user, node, 4080, 80)
    assert len(await w.rows()) == 2


async def test_public_link_counts_the_time_it_asked_for_more(settings, film):
    user, node = film
    w = World(settings)
    s = play(user, node, link_id=uuid.uuid4())
    for seconds in (10, 20, 30, 40):
        s.last_seen = at(seconds)
        await w.recorder.round(at(seconds))
    [row] = await w.rows()
    assert row.public and row.played_ms >= 30_000


async def test_notification_and_no_address(client, admin, settings, film, monkeypatch):
    _, node = film
    await new_user(client, admin[0], "eva@example.com")
    async with maker(settings)() as session:
        eva = await session.scalar(select(User.id).where(User.email == "eva@example.com"))
    options = {"bewaar_ip": False, "melding_start": True, "melding_stop": True}
    monkeypatch.setattr(K, "options", lambda: options)
    w = World(settings)
    play(eva, node).closed = None
    await w.progress(eva, node, 30, 30)
    await w.progress(eva, node, 60, 60)
    sessions.reset()
    await w.recorder.round(at(70))
    [row] = await w.rows()
    assert row.ip == ""
    async with w.maker() as session:
        told = list(
            await session.scalars(select(Notification).where(Notification.kind == "playback"))
        )
    assert sorted(n.params["state"] for n in told) == ["start", "stop"]
    assert {n.user_id for n in told} == {film[0]}


async def _log(settings, *rows: PlayLog) -> None:
    async with maker(settings)() as session:
        session.add_all(rows)
        await session.commit()


async def test_everyone_sees_their_own(client, admin, settings, film):
    headers, _ = admin
    user, node = film
    other = await new_user(client, headers, "eva@example.com")
    async with maker(settings)() as session:
        eva = await session.scalar(select(User.id).where(User.email == "eva@example.com"))
    now = datetime.now(UTC)
    await _log(
        settings,
        PlayLog(user_id=user, node_id=node, kind="movie", title="=Film", started_at=now,
                ended_at=now, played_ms=3_600_000, mode="direct", client="TV", ip="192.0.2.1"),
        PlayLog(user_id=eva, kind="episode", title="S01E01 Begin", show="Reeks", started_at=now,
                ended_at=now, played_ms=1_800_000, mode="transcode", reasons="hdr", ip="192.0.2.2"),
        PlayLog(user_id=eva, kind="movie", title="Oud", started_at=now - timedelta(days=60),
                ended_at=now, played_ms=60_000, mode="remux"),
        PlayLog(user_id=eva, kind="movie", title="Link", started_at=now, ended_at=now,
                played_ms=60_000, mode="direct", public=True),
    )  # fmt: skip

    async def get(where="", who=headers, **params):
        r = await client.get(f"{API}{where}", params=params, headers=who)
        assert r.status_code == 200, r.text
        return r.json()

    all_ = await get()
    assert all_["plays"] == 3 and all_["viewers_count"] == 2 and all_["unit"] == "day"
    assert len(all_["days"]) == 30 and all_["days"][-1]["direct"] == 1.02
    assert [s["title"] for s in all_["shows"]] == ["Reeks"]
    assert all_["reasons"] == [{"name": "hdr", "plays": 1}]
    assert (await get(user=str(eva)))["plays"] == 2
    assert (await get(days=0))["plays"] == 4
    assert len(await get("/kijkers")) == 2

    mine = await get(who=other, days=0, user=str(user))  # asking for someone else does not help
    assert mine["plays"] == 2 and {m["title"] for m in mine["movies"]} == {"Oud"}
    page = await get("/geschiedenis", who=other)
    assert [i["title"] for i in page["items"]] == ["S01E01 Begin"] and page["items"][0]["ip"] == ""
    assert (await client.get(f"{API}/kijkers", headers=other)).status_code == 403

    assert (await get("/geschiedenis", q="reeks"))["total"] == 1
    assert (await get("/geschiedenis", q="100%"))["total"] == 0
    assert (await get("/geschiedenis", mode="transcode"))["total"] == 1

    r = await client.get(f"{API}/csv", headers=headers)
    lines = list(csv.DictReader(io.StringIO(r.text.lstrip("\ufeff"))))
    assert len(lines) == 4 and "'=Film" in {x["title"] for x in lines}

    first = (await get("/geschiedenis"))["items"][0]["id"]
    assert (await client.delete(f"{API}/{first}", headers=other)).status_code == 403
    assert (await client.delete(f"{API}/{first}", headers=headers)).status_code == 204
    assert (await get("/geschiedenis"))["total"] == 2


async def test_old_plays_go(settings, film):
    now = datetime.now(UTC)
    rows = [
        PlayLog(user_id=film[0], title=str(d), ip="192.0.2.1", started_at=now - timedelta(days=d))
        for d in (1, 40)
    ]
    await _log(settings, *rows)
    w = World(settings)
    await K.clean(w.maker, 0)
    assert len(await w.rows()) == 2
    await K.clean(w.maker, 30)
    async with w.maker() as session:
        await K.forget_ips(session)
    assert [(r.title, r.ip) for r in await w.rows()] == [("1", "")]
