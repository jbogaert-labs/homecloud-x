"""Overnemen uit Actual: exports that are not what they seem (app/budget/actual.py)."""

import io
import sqlite3
import zipfile

import pytest

from app.budget import actual
from app.main import app
from app.plugins import runtime

TX = "CREATE TABLE transactions (id TEXT, date INTEGER, amount INTEGER, acct TEXT)"


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


@pytest.fixture
def make(tmp_path):
    def build(*statements: str):
        path = tmp_path / "db.sqlite"
        path.unlink(missing_ok=True)
        con = sqlite3.connect(path)
        for s in statements:
            con.execute(s)
        con.commit()
        con.close()
        return path

    return build


def test_only_real_tables(make):
    endless = (
        "CREATE VIEW notes AS WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) "
        "SELECT x AS id, x AS note FROM n"
    )
    got = actual.read(make(TX, "INSERT INTO transactions VALUES ('t', 20261101, 5, 'a')", endless))
    assert got["notes"] == [] and got["transactions"][0]["amount"] == 5
    with pytest.raises(actual.ActualError):
        actual.read(make("CREATE VIEW transactions AS SELECT 1 AS id"))


def test_calculated_columns_and_large_values(make):
    notes = "CREATE TABLE notes (id TEXT, extra TEXT, note TEXT AS (hex(zeroblob(9000000))))"
    got = actual.read(make(TX, notes, "INSERT INTO notes (id) VALUES ('n')"))
    assert got["notes"] == [{"id": "n", "note": None}]
    plain = "CREATE TABLE notes (id TEXT, note TEXT)"
    got = actual.read(make(TX, plain, "INSERT INTO notes VALUES ('n', hex(zeroblob(50000)))"))
    assert len(got["notes"][0]["note"]) == actual.MAX_VALUE


def test_row_limit(make, monkeypatch):
    monkeypatch.setattr(actual, "MAX_ROWS", 2)
    row = "INSERT INTO transactions VALUES ('t', 20261101, 5, 'a')"
    actual.read(make(TX, row, row))
    with pytest.raises(actual.ActualError):
        actual.read(make(TX, row, row, row))


@pytest.mark.anyio
async def test_metadata_and_wrong_values(client, admin, rt, make):
    headers, _ = admin
    db = make(TX, "CREATE TABLE accounts (id TEXT, name TEXT)",
              "INSERT INTO accounts VALUES ('a', 'Zicht')",
              "INSERT INTO transactions VALUES ('t', 20261101, 'veel', 'a')")  # fmt: skip
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(db, "db.sqlite")
        z.writestr("metadata.json", b"[" * 5_000_000)
    r = await client.put("/api/v1/budget/import/actual", content=out.getvalue(), headers=headers)
    assert r.status_code == 422, r.text
    assert (await client.get("/api/v1/budget/books", headers=headers)).json()["items"] == []
