"""Achtergrondwerk op één node (BACKLOG punt 45): app/singleton.py."""

from __future__ import annotations

import pytest

from app import reminders, singleton, subscriptions
from app.db import get_engine

pytestmark = pytest.mark.anyio


def test_vaste_sleutel():
    assert singleton.key_of("agenda-abonnementen") == singleton.key_of("agenda-abonnementen")
    assert singleton.key_of("agenda-abonnementen") != singleton.key_of("agenda-herinneringen")
    assert -(2**63) <= singleton.key_of("x") < 2**63


async def test_een_ronde_tegelijk(settings):
    """Op PostgreSQL krijgt maar één de ronde (zoals een tweede node); daarna weer wie wil. Op
    SQLite (één node) is elke ronde van jezelf."""
    pg = get_engine(settings).dialect.name == "postgresql"
    async with singleton.once(settings, "test") as first:
        assert first
        async with singleton.once(settings, "test") as second:
            assert second is not pg
        async with singleton.once(settings, "iets anders") as other:
            assert other
    async with singleton.once(settings, "test") as again:
        assert again


async def test_bezet_dan_overslaan(settings, monkeypatch):
    """Een andere node is bezig: de ronde van abonnementen en herinneringen doet niets."""
    if get_engine(settings).dialect.name != "postgresql":
        pytest.skip("alleen PostgreSQL heeft meer nodes")
    called = []

    async def spy(*_a, **_k):
        called.append(1)
        return 1

    monkeypatch.setattr(subscriptions, "_refresh_due", spy)
    monkeypatch.setattr(reminders, "_run_once", spy)
    async with singleton.once(settings, "agenda-abonnementen"):
        async with singleton.once(settings, "agenda-herinneringen"):
            assert await subscriptions.refresh_due(settings) == 0
            assert await reminders.run_once(settings) == 0
    assert called == []
    assert await subscriptions.refresh_due(settings) == 1
    assert await reminders.run_once(settings) == 1


async def test_wie_het_laatst_draaide(client, admin, settings):
    """BACKLOG punt 55: na een ronde staat bij de beheerder welke node, wanneer en of het lukte;
    een fout in de ronde staat erbij en gaat gewoon door naar de aanroeper."""
    headers, _ = admin
    async with singleton.once(settings, "test-ok") as mine:
        assert mine
    with pytest.raises(RuntimeError):
        async with singleton.once(settings, "test-fout"):
            raise RuntimeError("stuk")
    r = await client.get("/api/v1/admin/background", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    rounds = {x["name"]: x for x in body["rounds"]}
    assert rounds["test-ok"]["node"] == settings.node_name == body["node"]
    assert rounds["test-ok"]["error"] is None and rounds["test-ok"]["seconds"] >= 0
    assert rounds["test-fout"]["error"] == "RuntimeError: stuk"
    # Een gewone gebruiker mag het niet zien
    from tests.test_files import new_user

    eva = await new_user(client, headers, "eva@example.nl")
    assert (await client.get("/api/v1/admin/background", headers=eva)).status_code == 403


async def test_geannuleerd_is_gestopt_niet_mislukt(client, admin, settings):
    """Webcheck 20/12: a round cancelled by an update or restart (the downloader queue only ever
    ends that way) is recorded as stopped, not as "failed: CancelledError". Old records with
    that error show as stopped too."""
    import asyncio

    from app.models import Setting

    headers, _ = admin

    async def loop():
        async with singleton.once(settings, "test-lus"):
            await asyncio.sleep(3600)

    task = asyncio.create_task(loop())
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    from sqlalchemy.ext.asyncio import AsyncSession

    async with AsyncSession(get_engine(settings)) as session:
        session.add(
            Setting(
                key=singleton.PREFIX + "test-oud",
                value={
                    "node": "n1",
                    "started_at": "2026-12-19T08:20:00+00:00",
                    "seconds": 5.0,
                    "error": "CancelledError: ",
                },
            )
        )
        await session.commit()
    r = await client.get("/api/v1/admin/background", headers=headers)
    rounds = {x["name"]: x for x in r.json()["rounds"]}
    for name in ("test-lus", "test-oud"):
        assert rounds[name]["error"] is None, rounds[name]
        assert rounds[name]["stopped"] is True


async def test_unchanged_round_is_not_written_every_time(client, admin, settings):
    """Nakijkronde 22/12: an idle server wrote a row after every round (24 syncs a minute). An
    unchanged outcome is now written at most every RECORD_EVERY_S, a change (an error) at once,
    and /beheer still shows this node's latest round."""
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.models import Setting

    headers, _ = admin

    async def stored() -> dict:
        async with AsyncSession(get_engine(settings)) as session:
            row = await session.get(Setting, singleton.PREFIX + "test-rust")
            return dict(row.value)

    async with singleton.once(settings, "test-rust"):
        pass
    first = await stored()
    async with singleton.once(settings, "test-rust"):
        pass
    # Same outcome: the row stays as it was, the overview shows the newer round
    assert await stored() == first
    r = await client.get("/api/v1/admin/background", headers=headers)
    shown = {x["name"]: x for x in r.json()["rounds"]}["test-rust"]
    from datetime import datetime

    assert datetime.fromisoformat(shown["started_at"]) > datetime.fromisoformat(first["started_at"])

    # A different outcome is written right away
    with pytest.raises(RuntimeError):
        async with singleton.once(settings, "test-rust"):
            raise RuntimeError("stuk")
    assert (await stored())["error"] == "RuntimeError: stuk"
