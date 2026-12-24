"""Archives with a password: zip through libarchive, 7z and rar through the program unar.

files/password.rar is rar5-psw.rar from the tests of rarfile 4.2 (ISC license, Copyright (c)
2005-2024 Marko Kreen); its password is "password". The 7z was made with 7-Zip 23.01 (-mhe=on)."""

from __future__ import annotations

import base64
import shutil
import subprocess
from pathlib import Path

import pytest

from app import archive_work
from app.archive_work import Fail, unpack
from tests.test_files import put, root

pytestmark = pytest.mark.anyio
RAR = Path(__file__).parent / "files" / "password.rar"
SEVEN = base64.b64decode(
    "N3q8ryccAARiT9wa0AAAAAAAAAA+AAAAAAAAALqPlgalB6zZ2xr9BJrQ9R0Bm3TkcfhRBkj1AYTHCCYf0JMCg/sy"
    "DdkuwvxtzZGArwDEGj2oSLwsmj8toDtJHqIdjVABROMqXbY/zw8jRb1VlGm3gLs1T4IRW3yrs/JPY0AAzpCUsXlR"
    "+aVubX/IEMTzG3fQStdpXIeI8viOTbGx/rY/KCsX72+ZQODkDjcNkEC6h2M+kDIewsWB1BaOvFn2mumACnoMonpe"
    "Y6+T0NTERYuV6lNTVwCluPsWsxteiPLJqG3HfEnlXHdI/shyaDb3Oy8/FwYwAQmAoAAHCwEAAiQG8QcBElMPQ1+9"
    "ITGg1iujqWuSUjNuriMDAQEFXQAQAAABAAyAmYDWCgHBwNAUAAA="
)
needs_unar = pytest.mark.skipif(shutil.which("unar") is None, reason="unar ontbreekt")


@pytest.fixture
def out(tmp_path):
    folder = tmp_path / "out"
    folder.mkdir()
    return folder


@pytest.fixture
def locked_zip(tmp_path) -> Path:
    if shutil.which("bsdtar") is None:
        pytest.skip("bsdtar ontbreekt")
    source = tmp_path / "in"
    (source / "map").mkdir(parents=True)
    (source / "map" / "a.txt").write_text("hallo " * 500)
    target = tmp_path / "a.zip"
    subprocess.run(
        ["bsdtar", "-a", "-cf", str(target), "--options", "zip:encryption=aes256",
         "--passphrase", "geheim é", "-C", str(source), "map"],
        check=True,
    )  # fmt: skip
    return target


def code_of(path: Path, out: Path, *words: str, limit: int = 100_000) -> str:
    with pytest.raises(Fail) as e:
        unpack(path, out, limit, list(words))
    return e.value.code


def files(found) -> dict[str, int]:
    return {"/".join(m.parts): m.tmp.stat().st_size for m in found if m.tmp}


def test_zip(locked_zip, out):
    assert code_of(locked_zip, out) == "archive_password"
    assert code_of(locked_zip, out, "fout") == "archive_password"
    assert not list(out.iterdir()) or code_of(locked_zip, out, "x") == "archive_password"
    assert files(unpack(locked_zip, out, 100_000, ["fout", "geheim é"])) == {"map/a.txt": 3000}


@needs_unar
def test_rar_and_7z(tmp_path, out):
    assert code_of(RAR, out) == "archive_password"
    assert code_of(RAR, out, "fout") == "archive_password"
    found = unpack(RAR, out, 100_000, ["fout", "password"])
    assert files(found) == {"stest1.txt": 2048, "stest2.txt": 2048}
    # Only numbered files are left, never a name from the archive
    assert all(x.name.isdigit() and x.is_file() for x in out.iterdir())
    assert code_of(RAR, out, "password", limit=1000) == "archive_too_big"

    # Also the names inside are encrypted
    seven = tmp_path / "a.7z"
    seven.write_bytes(SEVEN)
    assert code_of(seven, out) == "archive_password"
    for x in out.iterdir():
        shutil.rmtree(x) if x.is_dir() else x.unlink()
    assert files(unpack(seven, out, 100_000, ["geheim"])) == {"src/b.txt": 1, "src/map/a.txt": 5000}


@needs_unar
def test_links_and_the_real_size_are_not_trusted(tmp_path, out, monkeypatch):
    """A link never reaches the disk, and what comes out is measured too."""
    asked = []
    real = subprocess.Popen

    def popen(args, **kw):
        asked.append(args)
        return real(args, **kw)

    monkeypatch.setattr(archive_work.subprocess, "Popen", popen)
    from tests.tools.test_archief_7z_rar import RAR3_LINKS

    src = tmp_path / "links.rar"
    src.write_bytes(RAR3_LINKS)
    found = archive_work._unar(src, out, 100_000, "x")
    assert files(found) == {"data.txt": 5}
    unar = next(a for a in asked if a[0] == "unar")
    assert unar[unar.index(str(src)) + 1 :] == ["1"]  # the two links were not even asked for


@needs_unar
async def test_extract_asks_for_the_password(client, admin):
    headers, _ = admin
    top = (await root(client, headers))["folder"]["id"]
    node = (await put(client, headers, top, "a.rar", RAR.read_bytes())).json()
    url = "/api/v1/tools/archive/extract"
    r = await client.post(url, json={"id": node["id"]}, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "archive_password"
    r = await client.post(url, json={"id": node["id"], "passwords": ["a\0b"]}, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] != "archive_password"
    r = await client.post(url, json={"id": node["id"], "passwords": ["password"]}, headers=headers)
    assert r.status_code == 201, r.text
    listing = await client.get(f"/api/v1/files/{r.json()['id']}/children", headers=headers)
    assert sorted(n["name"] for n in listing.json()["children"]) == ["stest1.txt", "stest2.txt"]
