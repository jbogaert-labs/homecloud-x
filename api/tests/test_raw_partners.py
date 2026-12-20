"""photo_info.raw_partners: the RAW file next to a JPEG or HEIC (a stack, like PhotoPrism).

The lookup goes through the index on the folded name (search_name); these cases pin what it
finds, so it stays the same as the comparison without capitals it replaced."""

from __future__ import annotations

import pytest

from app import photo_info
from tests.factories import create_file, create_folder, create_user, maker

pytestmark = pytest.mark.anyio


async def test_raw_partners_finds_the_raw_with_the_same_name(settings):
    async with maker(settings)() as session:
        user = await create_user(session, "raw@example.com")
        here = await create_folder(session, user, name="Camera")
        there = await create_folder(session, user, name="Elders")
        jpg = await create_file(
            session, user, here.id, "IMG_0001.JPG", data=b"j1", mime="image/jpeg"
        )
        raw = await create_file(
            session, user, here.id, "img_0001.cr2", data=b"r1", mime="image/x-canon-cr2"
        )
        alone = await create_file(
            session, user, here.id, "IMG_0002.jpg", data=b"j2", mime="image/jpeg"
        )
        # Same name, but in another folder: no partner
        await create_file(
            session, user, there.id, "IMG_0002.NEF", data=b"r2", mime="image/x-nikon-nef"
        )
        # Not a RAW extension
        await create_file(session, user, here.id, "IMG_0002.txt", data=b"t2", mime="text/plain")
        heic = await create_file(
            session, user, here.id, "Été 3.heic", data=b"h3", mime="image/heic"
        )
        dng = await create_file(
            session, user, here.id, "ÉTÉ 3.DNG", data=b"r3", mime="image/x-adobe-dng"
        )
        # A RAW in the trash does not count
        gone = await create_file(
            session, user, here.id, "IMG_0004.jpeg", data=b"j4", mime="image/jpeg"
        )
        await create_file(
            session,
            user,
            here.id,
            "IMG_0004.arw",
            data=b"r4",
            mime="image/x-sony-arw",
            deleted=True,
        )
        await session.commit()
        found = await photo_info.raw_partners(session, [jpg, raw, alone, heic, dng, gone])
    assert found == {jpg.id: (raw.id, "img_0001.cr2"), heic.id: (dng.id, "ÉTÉ 3.DNG")}


async def test_raw_hidden_only_hides_a_raw_with_a_photo_of_the_same_name(settings):
    from sqlalchemy import select

    from app.models import Node

    async with maker(settings)() as session:
        user = await create_user(session, "stack@example.com")
        here = await create_folder(session, user, name="Camera")
        jpg = await create_file(session, user, here.id, "IMG_1.JPG", data=b"a", mime="image/jpeg")
        stacked = await create_file(session, user, here.id, "img_1.CR2", data=b"b", mime="image/x")
        alone = await create_file(session, user, here.id, "IMG_2.nef", data=b"c", mime="image/x")
        accent = await create_file(session, user, here.id, "Été.dng", data=b"d", mime="image/x")
        # Accents count: "Ete.jpg" is not the photo of "Été.dng"
        await create_file(session, user, here.id, "Ete.jpg", data=b"e", mime="image/jpeg")
        heic = await create_file(session, user, here.id, "Été 2.HEIC", data=b"f", mime="image/heic")
        stacked2 = await create_file(session, user, here.id, "Été 2.ARW", data=b"g", mime="image/x")
        await session.commit()
        hidden = set(
            await session.scalars(
                select(Node.id).where(Node.parent_id == here.id, photo_info.raw_hidden(Node))
            )
        )
    assert hidden == {stacked.id, stacked2.id}
    assert {jpg.id, alone.id, accent.id, heic.id}.isdisjoint(hidden)
