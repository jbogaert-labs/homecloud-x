"""The names the platform stores once for a new user (first calendar, address book, task list):
in the language of the user, else of the request, else of the installation (vertaal.english_for)."""

import pytest

from app import errors, vertaal
from app.main import app
from app.plugins import runtime

pytestmark = pytest.mark.anyio


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


def test_order_of_languages(monkeypatch):
    monkeypatch.setattr(errors, "installation_locale", ["nl"])
    assert vertaal.english_for("en") and not vertaal.english_for("nl")
    assert not vertaal.english_for(None)
    monkeypatch.setattr(errors, "installation_locale", ["en"])
    assert vertaal.english_for(None)
    token = vertaal.ASKED.set(False)  # the request asked for Dutch
    try:
        assert not vertaal.english_for(None) and vertaal.english_for("en")
    finally:
        vertaal.ASKED.reset(token)


@pytest.mark.parametrize(
    ("language", "names"),
    [
        ("en-US,en;q=0.9", ("Personal", "Contacts", "Tasks")),
        ("nl", ("Persoonlijk", "Contacten", "Taken")),
    ],
)
async def test_first_names(client, admin, rt, language, names):
    headers = {**admin[0], "Accept-Language": language}
    view = (await client.get("/api/v1/agenda", headers=headers)).json()
    lists = (await client.get("/api/v1/taken/overview", headers=headers)).json()["lists"]
    calendars = [c["name"] for c in view["calendars"]]
    assert names[0] in calendars
    assert [c["name"] for c in view["addressbooks"]] == [names[1]]
    assert [li["name"] for li in lists] == [names[2]]
