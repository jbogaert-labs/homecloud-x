"""app.cli blobs-check: the database against the files on disk (app/blobcheck.py)."""

from __future__ import annotations

import hashlib
import os
import time

import pytest

from app import blobcheck
from app.models import Blob
from app.storage import BlobStore
from tests.factories import maker

pytestmark = pytest.mark.anyio


def _loose(store: BlobStore, data: bytes, age: float) -> str:
    sha = hashlib.sha256(data).hexdigest()
    path = store.main_path(sha)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (time.time() - age,) * 2)
    return sha


async def test_missing_wrong_and_loose(client, settings):
    store = BlobStore(settings.blob_dir)
    shas = [_loose(store, data, 2 * blobcheck.MIN_AGE) for data in (b"aa", b"bb", b"cc")]
    async with maker(settings)() as s:
        s.add_all(Blob(sha256=sha, size=2, ref_count=1) for sha in shas)
        await s.commit()
    assert (await blobcheck.check(settings)).ok
    store.path(shas[0]).unlink()
    store.path(shas[1]).write_bytes(b"cut")
    os.utime(store.path(shas[1]), (1, 1))
    old = _loose(store, b"old", 2 * blobcheck.MIN_AGE)
    new = _loose(store, b"new", 60)  # an upload that is still busy

    found = await blobcheck.check(settings)
    assert (found.missing, found.wrong_size) == ([shas[0]], [shas[1]])
    assert [p.name for p in found.loose] == [old] and found.loose_bytes == 3
    assert store.path(old).is_file()  # only looked

    found = await blobcheck.check(settings, move=True)
    assert found.moved == 1 and not store.path(old).exists()
    assert (settings.data_dir / blobcheck.ASIDE / old).read_bytes() == b"old"
    assert store.path(new).is_file() and store.path(shas[2]).is_file()
