"""app/safecopy.py: no hard links on SeaweedFS, and a source that stays until its copy is proven."""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from app import safecopy, tmpclean
from app.arr import engine, lidarr
from app.boeken import engine as books
from app.sync.fs import Fs

ROOT = "22 1 8:1 / / rw,relatime - ext4 /dev/sda1 rw\n"
SEAWEED = "58 22 0:43 / {} rw,nosuid,relatime - fuse.seaweedfs 127.0.0.1:8888:/ rw,user_id=0\n"


@pytest.fixture
def mounts(tmp_path, monkeypatch):
    """Sets the mount table that links_safe reads."""
    table = tmp_path / "mountinfo"
    monkeypatch.setattr(safecopy, "MOUNTINFO", table)

    def write(*lines: str) -> None:
        table.write_text("".join(lines))

    write(ROOT)
    return write


@pytest.fixture
def seaweed(tmp_path, mounts, monkeypatch):
    """A folder on a SeaweedFS mount, where any hard link is an error."""
    data = tmp_path / "data"
    data.mkdir()
    mounts(ROOT, SEAWEED.format(data))

    def no_link(*args, **kwargs):
        raise AssertionError("hard link on SeaweedFS")

    monkeypatch.setattr(os, "link", no_link)
    return data


def damage(monkeypatch) -> None:
    """The storage returns other content than was written."""
    monkeypatch.setattr(safecopy, "sha_on_disk", lambda path: "0" * 64)


def test_links_safe_follows_the_deepest_mount(tmp_path, mounts) -> None:
    data = tmp_path / "my data"
    (data / "blobs").mkdir(parents=True)
    escaped = str(data).replace(" ", "\\040")
    assert safecopy.links_safe(data)
    mounts(ROOT, SEAWEED.format(escaped))
    assert not safecopy.links_safe(data) and not safecopy.links_safe(data / "blobs")
    assert safecopy.links_safe(tmp_path)
    # Not a prefix of the name: "my data2" is not on the mount
    assert safecopy.links_safe(tmp_path / "my data2")
    # An ordinary disk mounted inside it, and one mounted over it
    mounts(ROOT, SEAWEED.format(escaped), f"60 58 8:2 / {escaped}/blobs rw - ext4 /dev/sdb1 rw\n")
    assert safecopy.links_safe(data / "blobs") and not safecopy.links_safe(data)
    mounts(ROOT, SEAWEED.format(escaped), f"60 58 8:2 / {escaped} rw - ext4 /dev/sdb1 rw\n")
    assert safecopy.links_safe(data)


def test_links_safe_through_a_symlink(tmp_path, seaweed) -> None:
    (tmp_path / "alias").symlink_to(seaweed)
    assert not safecopy.links_safe(tmp_path / "alias")


def test_an_unknown_mount_is_not_safe(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(safecopy, "MOUNTINFO", tmp_path / "missing")
    assert not safecopy.links_safe(tmp_path)


def test_copy_verified(tmp_path, monkeypatch) -> None:
    src, dest = tmp_path / "a", tmp_path / "b"
    src.write_bytes(b"content" * 1000)
    os.utime(src, (1000, 1000))
    safecopy.copy_verified(src, dest)
    assert dest.read_bytes() == src.read_bytes() and dest.stat().st_mtime == 1000
    assert dest.stat().st_ino != src.stat().st_ino
    # A copy that does not match leaves the old file and no temporary file
    src.write_bytes(b"new")
    with monkeypatch.context() as m:
        damage(m)
        with pytest.raises(safecopy.CopyMismatch):
            safecopy.copy_verified(src, dest)
    with pytest.raises(safecopy.CopyMismatch):
        safecopy.copy_verified(src, dest, sha="1" * 64)
    assert dest.read_bytes() == b"content" * 1000
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a", "b"]


@pytest.mark.parametrize("place", [engine._place, books._place])
def test_staging_a_download_copies_on_seaweedfs(seaweed, monkeypatch, place) -> None:
    src, dest = seaweed / "download.mkv", seaweed / "staged.mkv"
    src.write_bytes(b"film" * 100)
    with monkeypatch.context() as m:
        damage(m)
        with pytest.raises(OSError):  # the caller keeps the download
            place(src, dest)
    assert not dest.exists()
    place(src, dest)
    place(src, dest)  # again after a round that stopped halfway
    assert dest.read_bytes() == src.read_bytes()
    assert src.stat().st_nlink == dest.stat().st_nlink == 1
    dest.write_bytes(b"half")
    place(src, dest)
    assert dest.read_bytes() == src.read_bytes()


def test_staging_a_download_still_links_elsewhere(tmp_path, mounts) -> None:
    src, dest = tmp_path / "a.mkv", tmp_path / "b.mkv"
    src.write_bytes(b"film")
    engine._place(src, dest)
    assert dest.samefile(src)


def test_lidarr_keeps_the_album_until_the_copy_is_proven(seaweed, monkeypatch) -> None:
    album = seaweed / "import/lidarr/Artist/Album"
    album.mkdir(parents=True)
    track = album / "01.flac"
    track.write_bytes(b"music" * 100)
    with monkeypatch.context() as m:
        damage(m)
        with pytest.raises(OSError):
            lidarr.stage_album(seaweed, 7, [track])
    assert track.read_bytes() == b"music" * 100
    # A staged file of the same name with other content does not count as a copy
    staged = seaweed / "import/arr/lidarr-7/Artist/Album/01.flac"
    staged.write_bytes(b"half")
    lidarr.stage_album(seaweed, 7, [track])
    assert staged.read_bytes() == b"music" * 100 and not track.exists()


@pytest.mark.anyio
async def test_sync_never_links_a_blob_on_seaweedfs(seaweed) -> None:
    from app.storage import BlobStore, hash_file

    raw = seaweed / "raw"
    raw.write_bytes(b"photo" * 100)
    sha = hash_file(raw)
    blobs = BlobStore(seaweed / "blobs")
    await blobs.adopt(raw, sha)
    fs = SimpleNamespace(blobs=blobs, blob_path=blobs.path)
    fs.new_temp = lambda: Fs.new_temp(fs)
    tmp = await Fs.link_blob(fs, sha)
    assert hash_file(tmp) == sha and blobs.path(sha).stat().st_nlink == 1
    # A damaged blob is reported, not passed on
    blobs.path(sha).write_bytes(b"other")
    with pytest.raises(safecopy.CopyMismatch):
        await Fs.link_blob(fs, sha)


def test_tmpclean_leaves_second_names_on_seaweedfs(tmp_path, mounts) -> None:
    folder = tmp_path / "blobs/.tmp"
    folder.mkdir(parents=True)
    (tmp_path / "source").write_bytes(b"x")
    os.link(tmp_path / "source", folder / "import-link-old")
    (folder / "upload").write_bytes(b"y")
    mounts(ROOT, SEAWEED.format(tmp_path))
    assert tmpclean._sweep(folder, None) == 1
    assert [p.name for p in folder.iterdir()] == ["import-link-old"]
    mounts(ROOT)
    assert tmpclean._sweep(folder, None) == 1
