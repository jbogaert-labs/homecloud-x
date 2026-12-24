"""Plugin defaults of a new installation versus an update (catalog.Plugin.default_on and
plugins.keep_old_defaults): a fresh install starts without the download and IPTV plugins and
without experimental plugins; an installation that is already in use keeps everything on that
was on by default before."""

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import plugins
from app.db import get_engine
from app.models import Setting
from app.plugins import catalog

pytestmark = pytest.mark.anyio

OPT_IN = {"tpb", "mediabeheer", "lidarr", "youtube", "iptv", "downloader", "statusadres"}


@pytest.fixture
def new_defaults(monkeypatch, settings):
    """The suite runs with PLATFORM_PLUGIN_DEFAULTS=aan (tests/conftest.py); these tests not."""
    monkeypatch.setattr(plugins, "all_defaults", False)
    return settings.model_copy(update={"plugin_defaults": ""})


def test_new_installation_defaults():
    by_id = catalog.by_id()
    for plugin_id in OPT_IN:
        assert by_id[plugin_id].old_default_on and not by_id[plugin_id].default_on, plugin_id
    for plugin in catalog.PLUGINS:
        if plugin.experimental and plugin.id not in catalog.EXPERIMENTAL_ON_NEW_INSTALL:
            assert not plugin.default_on, plugin.id
    # The core of a fresh install stays on
    for plugin_id in ("agenda", "dashboard", "nas", "apps", "updates"):
        assert by_id[plugin_id].default_on, plugin_id
    # Defaults only ever get stricter: nothing that was off is on now
    assert all(p.old_default_on for p in catalog.PLUGINS if p.default_on)


async def _stored(settings) -> dict:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        row = await session.get(Setting, plugins.KEY)
        return dict(row.value) if row is not None else {}


async def test_fresh_install_gets_the_new_defaults(new_defaults):
    assert await plugins.keep_old_defaults(new_defaults) == []
    assert await _stored(new_defaults) == {}
    state = plugins.effective(None)
    assert not any(state[p]["enabled"] for p in OPT_IN)
    assert not state["weer"]["enabled"] and state["agenda"]["enabled"]
    # Once per database: a user later on changes nothing
    assert await plugins.keep_old_defaults(new_defaults) == []


async def test_update_keeps_what_was_on(client, admin, new_defaults):
    headers, _ = admin
    # The admin turned The Pirate Bay off before the update
    r = await client.post("/api/v1/admin/plugins/tpb/disable", headers=headers)
    assert r.status_code == 200, r.text
    pinned = await plugins.keep_old_defaults(new_defaults)
    assert "tpb" not in pinned  # their own choice stays
    assert {"mediabeheer", "lidarr", "youtube", "iptv", "downloader", "weer"} <= set(pinned)
    assert "agenda" not in pinned  # default on both before and now
    # Not there before the update: watch statistics must not start recording on their own
    assert not catalog.NEW_SINCE_0_10_1 & set(pinned)
    stored = await _stored(new_defaults)
    assert stored["tpb"]["enabled"] is False
    assert stored["weer"]["enabled"] is True
    state = plugins.effective(stored)
    assert state["youtube"]["enabled"] and state["weer"]["enabled"]
    assert not any(state[p]["enabled"] for p in catalog.NEW_SINCE_0_10_1)
    # The second start does nothing more
    assert await plugins.keep_old_defaults(new_defaults) == []
