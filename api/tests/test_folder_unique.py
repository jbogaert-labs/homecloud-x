"""One live name per folder, also under concurrent requests (migration 0074).

The API checked for a sibling with the same name and then inserted, so ten requests that
arrived together all passed the check and made ten folders with one name. The partial unique
index ux_node_parent_live_name on (parent_id, lower(name)) for live nodes closes that window:
one request wins, the others get 409 name_taken.
"""

import asyncio
import uuid
from datetime import UTC, datetime

import pytest
from alembic import command
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db import get_engine
from app.models import Node
from app.routers import files
from app.text import fold
from tests.test_migration_0006 import migrate


async def _root(client, headers) -> str:
    return (await client.get("/api/v1/files/root", headers=headers)).json()["folder"]["id"]


@pytest.mark.anyio
async def test_ten_folders_with_one_name_at_once(client, admin, settings, monkeypatch):
    headers, _ = admin
    root_id = await _root(client, headers)
    # Widen the window between the check and the insert, as a busy server does
    real = files.sibling

    async def slow_sibling(*args, **kwargs):
        found = await real(*args, **kwargs)
        await asyncio.sleep(0.05)
        return found

    monkeypatch.setattr(files, "sibling", slow_sibling)

    async def make():
        return await client.post(
            f"/api/v1/files/{root_id}/folders", json={"name": "Samen"}, headers=headers
        )

    answers = await asyncio.gather(*(make() for _ in range(10)))
    codes = sorted(r.status_code for r in answers)
    assert codes == [201] + [409] * 9, [r.text for r in answers]
    assert {r.json()["detail"]["code"] for r in answers if r.status_code == 409} == {"name_taken"}

    async with async_sessionmaker(get_engine(settings))() as session:
        count = await session.scalar(
            select(func.count()).where(Node.parent_id == uuid.UUID(root_id), Node.name == "Samen")
        )
    assert count == 1


@pytest.mark.anyio
async def test_trashed_folder_does_not_block_its_name(client, admin):
    headers, _ = admin
    root_id = await _root(client, headers)
    url = f"/api/v1/files/{root_id}/folders"
    first = (await client.post(url, json={"name": "Weg"}, headers=headers)).json()["id"]
    assert (await client.delete(f"/api/v1/files/{first}", headers=headers)).status_code in (
        200,
        204,
    )
    again = await client.post(url, json={"name": "weg"}, headers=headers)
    assert again.status_code == 201, again.text
    # Back from the trash: it gets a numbered name instead of colliding
    r = await client.post(f"/api/v1/files/{first}/restore", headers=headers)
    assert r.status_code == 200, r.text
    names = sorted(
        c["name"]
        for c in (await client.get(f"/api/v1/files/{root_id}/children", headers=headers)).json()[
            "children"
        ]
    )
    assert names == ["Weg (1)", "weg"]


@pytest.mark.anyio
async def test_migration_keeps_existing_twins_under_new_names(client, admin, settings):
    """Twins from before the index all stay, with their content; only the names change."""
    headers, _ = admin
    root_id = uuid.UUID(await _root(client, headers))
    await migrate(settings, command.downgrade, "0073")
    async with async_sessionmaker(get_engine(settings))() as session:
        owner = (await session.get(Node, root_id)).owner_id
        made = [
            Node(
                id=uuid.uuid4(),
                parent_id=root_id,
                owner_id=owner,
                name=name,
                kind=kind,
                created_at=at,
            )
            for name, kind, at in [
                ("Vakantie", "dir", datetime(2026, 1, 1, tzinfo=UTC)),
                ("vakantie", "dir", datetime(2026, 1, 2, tzinfo=UTC)),
                ("Vakantie", "dir", datetime(2026, 1, 3, tzinfo=UTC)),
                ("Vakantie (1)", "dir", datetime(2026, 1, 4, tzinfo=UTC)),
                ("a.txt", "file", datetime(2026, 1, 1, tzinfo=UTC)),
                ("A.txt", "file", datetime(2026, 1, 2, tzinfo=UTC)),
            ]
        ]
        ids = [n.id for n in made]
        session.add_all(made)
        await session.commit()

    await migrate(settings, command.upgrade, "head")

    async with async_sessionmaker(get_engine(settings))() as session:
        rows = await session.execute(
            select(Node.id, Node.name, Node.search_name).where(Node.id.in_(ids))
        )
        names = {i: (n, s) for i, n, s in rows}
    assert len(names) == 6  # nothing deleted
    assert [names[i][0] for i in ids] == [
        "Vakantie",
        "vakantie (2)",
        "Vakantie (3)",
        "Vakantie (1)",
        "a.txt",
        "A (1).txt",
    ]
    assert names[ids[1]][1] == fold("vakantie (2)")
    # And the index holds from now on
    r = await client.post(
        f"/api/v1/files/{root_id}/folders", json={"name": "VAKANTIE"}, headers=headers
    )
    assert r.status_code == 409
