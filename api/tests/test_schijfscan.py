"""The disk of the server in Disk usage (plugin schijfgebruik; app/schijfscan.py,
app/schijflezer.py, routers/schijfscan.py)."""

from __future__ import annotations

import gzip
import io
import os
import stat
import threading
from pathlib import Path

import anyio
import pytest

from app import schijflezer
from app import schijfscan as S
from app.main import app
from app.plugins import runtime
from app.routers import schijfscan as R
from tests.test_files import new_user

pytestmark = pytest.mark.anyio
API = "/api/v1/schijfgebruik/server"


@pytest.fixture(autouse=True)
def _no_reads_left():
    """The reads and trees live in the process: every test starts and ends without them."""
    S.jobs.job, S.jobs.trees = None, []
    yield
    if (job := S.jobs.running()) is not None:
        job.stop.set()
        assert job.thread is not None
        job.thread.join(10)
    S.jobs.job, S.jobs.trees = None, []


def make(top: Path) -> Path:
    """top/d/e/big (100 kB, also as top/d/same), top/d/note.txt, top/video.mkv, a link to a file,
    a link that leads nowhere and a link back to the top."""
    (top / "d" / "e").mkdir(parents=True)
    (top / "d" / "e" / "big").write_bytes(b"x" * 100_000)
    os.link(top / "d" / "e" / "big", top / "d" / "same")
    (top / "d" / "note.txt").write_bytes(b"n" * 3000)
    (top / "video.mkv").write_bytes(b"v" * 50_000)
    (top / "to-note").symlink_to(top / "d" / "note.txt")
    (top / "nowhere").symlink_to(top / "gone")
    (top / "loop").symlink_to(top)
    return top


def names(items) -> list[str]:
    return [i["name"] for i in items]


# --- reading --------------------------------------------------------------------------------------


def test_a_folder_adds_up(tmp_path):
    top = make(tmp_path / "top")
    tree = S.Reader(str(top)).run()
    root = tree.root
    assert tree.complete and tree.path == str(top)
    # d, d/e; big, same, note.txt, video.mkv and the three links: a link is never followed
    assert (root.dirs, root.files) == (2, 7)
    d = tree.find(f"{top}/d")
    # Both names of the hard link carry half: together it counts once
    assert 100_000 <= d.alloc - 2 * 4096 < 100_000 + 3 * 4096 and d.files == 3
    assert d.size == 100_000 + 3000
    view = tree.view(root)
    assert names(view["items"])[:2] == ["d", "video.mkv"]
    assert view["count"] == 5 and view["more"] is None
    video = view["items"][1]
    assert (video["kind"], video["type"], video["bytes"]) == ("file", "video", 50_000)
    assert video["mode"].startswith("-rw") and video["owner"]
    links = {i["name"]: i for i in view["items"] if i["kind"] == "link"}
    assert links["nowhere"]["flags"] == ["broken"] and links["to-note"]["flags"] == []
    same = next(i for i in tree.view(d)["items"] if i["name"] == "same")
    assert same["links"] == 2 and "hard" in same["flags"] and same["bytes"] == 100_000
    # The map: a folder shows what is in it, as deep as it stays visible
    block = view["map"][0]
    assert block["name"] == "d" and {c["name"] for c in block["children"]} >= {"e", "same"}
    e = next(c for c in block["children"] if c["name"] == "e")
    assert names(e["children"]) == ["big"]
    assert [t["key"] for t in view["types"]][:2] == ["other", "video"]
    assert tree.find(f"{top}/nothing") is None and tree.find("/elsewhere") is None


def test_sorting_and_pages(tmp_path):
    for i in range(5):
        (tmp_path / f"f{i}").write_bytes(b"x" * (i + 1) * 5000)
    (tmp_path / "Zed").mkdir()
    tree = S.Reader(str(tmp_path)).run()
    root = tree.root
    assert names(tree.view(root, "name", False)["items"]) == ["f0", "f1", "f2", "f3", "f4", "Zed"]
    assert names(tree.view(root, "name", True)["items"])[0] == "Zed"
    assert names(tree.view(root, "bytes", True)["items"])[:2] == ["f4", "f3"]
    assert names(tree.view(root, "bytes", False)["items"])[:2] == ["Zed", "f0"]
    assert names(tree.view(root, "dirs", True)["items"])[0] == "Zed"
    page = tree.view(root, "name", False, offset=4)
    assert names(page["items"]) == ["f4", "Zed"] and page["count"] == 6


def test_a_folder_that_cannot_be_read_counts_at_any_depth(tmp_path, monkeypatch):
    """Before, only the folders directly in the folder you looked at said "no access"; one deeper
    was left out without a word, so its folder looked smaller than it was."""
    top = make(tmp_path / "top")
    locked = top / "d" / "e"
    real = os.scandir

    def scandir(path):
        if str(path) == str(locked):
            raise PermissionError(13, "Permission denied", str(path))
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    tree = S.Reader(str(top)).run()
    assert tree.complete and tree.root.unread == 1
    d = tree.find(f"{top}/d")
    e = tree.find(str(locked))
    assert (e.kind, e.unread, e.read) == ("denied", 1, False)
    assert d.unread == 1 and d.files == 2  # what could be read still counts
    assert tree.unreadable(str(top)) == [str(locked)]
    assert tree.unreadable(f"{top}/d/e") == [str(locked)]
    assert tree.unreadable(f"{top}/other") == []
    row = next(i for i in tree.view(tree.root)["items"] if i["name"] == "d")
    assert row["unread"] == 1
    assert tree.statistics()["counts"]["unread"] == 1


def test_stopping_and_the_time_limit(tmp_path):
    top = make(tmp_path / "top")
    stop = threading.Event()
    stop.set()
    tree = S.Reader(str(top), stop).run()
    assert (tree.complete, tree.reason, tree.root.kind) == (False, "stopped", "part")
    tree = S.Reader(str(top), limit_s=1e-9).run()
    assert (tree.complete, tree.reason) == (False, "time")
    assert S.Reader(str(top), limit_s=0).run().complete


def test_a_large_folder_keeps_exact_totals_in_little_memory(tmp_path):
    for i in range(40):
        folder = tmp_path / f"m{i:02d}"
        folder.mkdir()
        for j in range(3):
            (folder / f"small{j}").write_bytes(b"s" * 10)
    (tmp_path / "m00" / "large.iso").write_bytes(b"L" * 3_000_000)
    whole = S.Reader(str(tmp_path)).run()
    tight = S.Reader(str(tmp_path), budget=30).run()
    assert whole.floor == 0 and whole.root.held == 1 + 40 + 121
    assert tight.floor > 0 and tight.root.held <= 30
    for name in ("files", "dirs", "size", "alloc", "newest"):
        assert getattr(tight.root, name) == getattr(whole.root, name), name
    # The large file is still there by name; what is small is added up where it was
    view = tight.view(tight.root)
    assert names(view["items"]) == ["m00"] and view["more"]["count"] == 39
    assert view["more"]["bytes"] == 39 * 30
    m00 = tight.view(tight.find(f"{tmp_path}/m00"))
    assert names(m00["items"]) == ["large.iso"]
    assert (m00["more"]["count"], m00["more"]["bytes"]) == (3, 30)
    assert tight.find(f"{tmp_path}/m01") is None
    assert tight.listed("largest")[0]["name"] == "large.iso"
    assert tight.statistics()["counts"]["files"] == 121


class _OtherDisks(S.Reader):
    """Every folder directly in the folder that is read looks like another disk."""

    def _enter(self, d, path, info, stack):
        super()._enter(d, path, info, stack)
        if path == self.path:
            stack[-1].dev = -1


def test_another_disk_is_named_and_only_read_when_asked(tmp_path):
    top = make(tmp_path / "top")
    tree = _OtherDisks(str(top)).run()
    d = tree.find(f"{top}/d")
    assert (d.kind, d.read, d.alloc) == ("mount", False, 0)
    assert (tree.root.dirs, tree.root.files) == (1, 4)
    row = next(i for i in tree.view(tree.root)["items"] if i["name"] == "d")
    assert row["kind"] == "mount" and row["mount"]
    # With `cross` it is read too, but never what is no disk (proc, sysfs)
    tree = _OtherDisks(str(top), cross=True).run()
    d = tree.find(f"{top}/d")
    assert (d.kind, d.read, d.files) == ("mount", True, 3)
    row = next(i for i in tree.view(tree.root)["items"] if i["name"] == "d")
    assert row["kind"] == "dir" and row["mount"]
    tree = _OtherDisks(str(top), cross=True, mounts={f"{top}/d": "proc"}).run()
    assert not tree.find(f"{top}/d").read


def test_exclude_rules(tmp_path):
    top = make(tmp_path / "top")
    (top / ".snapshot" / "daily").mkdir(parents=True)
    (top / ".snapshot" / "daily" / "f").write_bytes(b"x" * 9000)
    assert S.skipper("") is None and S.skipper(" , ") is None
    tree = S.Reader(str(top), skip=S.skipper(".snap*, nothing")).run()
    hidden = tree.find(f"{top}/.snapshot")
    assert (hidden.kind, hidden.read, hidden.files) == ("skipped", False, 0)
    assert tree.root.files == 7 and tree.root.dirs == 3
    # With a slash the rule is for the whole path
    tree = S.Reader(str(top), skip=S.skipper(f"{top}/d/e\nx")).run()
    assert tree.find(f"{top}/d/e").kind == "skipped" and tree.find(f"{top}/.snapshot").read


def test_lists_statistics_and_search(tmp_path):
    top = make(tmp_path / "top")
    os.utime(top / "video.mkv", (1_000_000_000, 1_000_000_000))  # September 2001
    tree = S.Reader(str(top)).run()
    assert tree.listed("largest")[0]["name"] in ("big", "same", "video.mkv")
    assert tree.listed("oldest")[0]["name"] == "video.mkv"
    assert tree.listed("oldest")[0]["folder"] == str(top)
    assert names(tree.listed("broken")) == ["nowhere"]
    assert sorted(names(tree.listed("linked"))) == ["big", "same"]
    assert tree.listed("sparse") == []
    numbers = tree.statistics()
    ext = {e["key"]: e for e in numbers["extensions"]}
    assert ext["mkv"]["files"] == 1 and ext["mkv"]["bytes"] == 50_000
    assert ext["txt"]["files"] == 1 and ext[""]["files"] == 5
    assert numbers["years"][0] == {"key": "2001", "files": 1, "size": ext["mkv"]["size"]}
    assert numbers["months"][0]["key"] == "2001-09"
    assert numbers["counts"] == {
        "files": 7,
        "dirs": 2,
        "links": 3,
        "special": 0,
        "hard": 2,
        "empty": 0,
        "unread": 0,
    }
    assert sum(s["files"] for s in numbers["sizes"]) == 7
    assert [s["from"] for s in numbers["sizes"]] == sorted(s["from"] for s in numbers["sizes"])

    def find(text, mode="contains", what="all", below=""):
        start = f"{top}/{below}".rstrip("/")
        found, count, whole = tree.search(tree.find(start), start, S.matcher(text, mode), what)
        assert whole and count == len(found)
        return sorted(f"{i['folder'][len(str(top)) :]}/{i['name']}" for i in found)

    assert find("NOTE") == ["/d/note.txt", "/to-note"]
    assert find("note", "starts") == ["/d/note.txt"]
    assert find("E", "exact") == ["/d/e"]
    assert find("*.mkv", "glob") == ["/video.mkv"]
    assert find("?", "glob") == ["/d", "/d/e"]
    assert find("e", what="dirs") == ["/d/e"]
    assert find("e", what="files", below="d") == ["/d/note.txt", "/d/same"]
    assert find("[") == []


def test_archives_and_disk_images_are_a_type_of_their_own(tmp_path):
    sizes = {"backup.tar.gz": 3000, "vm.QCOW2": 2000, "holiday.jpg": 1000, "notes": 10}
    for name, size in sizes.items():
        (tmp_path / name).write_bytes(b"x" * size)
    tree = S.Reader(str(tmp_path)).run()
    view = tree.view(tree.root)
    assert {x["name"]: x["type"] for x in view["items"]} == {
        "backup.tar.gz": "archive",
        "vm.QCOW2": "archive",
        "holiday.jpg": "image",
        "notes": "other",
    }
    assert view["types"][0]["key"] == "archive" and view["folder"]["type"] == "archive"


def test_names_that_are_no_utf8(tmp_path):
    raw = os.fsencode(tmp_path) + b"/caf\xe9"
    os.mkdir(raw)
    with open(raw + b"/\xff.bin", "wb") as f:
        f.write(b"x" * 10)
    tree = S.Reader(str(tmp_path)).run()
    view = tree.view(tree.root)
    assert view["items"][0]["name"] == "caf\ufffd"
    # The name as it is shown leads back to the folder
    inside = tree.find(f"{tmp_path}/caf\ufffd")
    assert inside is not None and tree.view(inside)["items"][0]["name"] == "\ufffd.bin"
    # ... and to the folder on the disk, so it can be opened and read on its own
    assert os.fsencode(S.inside(str(tmp_path), "caf\ufffd")) == os.path.realpath(raw)
    with pytest.raises(S.NotAllowed):
        S.inside(str(tmp_path), "nope\ufffd")


def test_the_mount_table(tmp_path):
    table = tmp_path / "mountinfo"
    table.write_text(
        "22 1 8:1 / / rw,relatime shared:1 - ext4 /dev/sda1 rw\n"
        "23 22 0:5 / /proc rw,nosuid - proc proc rw\n"
        "24 22 8:17 / /mnt/my\\040disk ro,noatime - xfs /dev/sdb1 ro\n"
        "25 22 0:40 / /data rw - fuse.seaweedfs seaweedfs:/buckets rw\n"
        "26 22 0:41 / /data rw - fuse.seaweedfs weed:/buckets rw\n"
        "broken line\n"
    )
    found = {m["path"]: m for m in S.mount_table(str(table))}
    assert set(found) == {"/", "/proc", "/mnt/my disk", "/data"}
    assert found["/mnt/my disk"] == {
        "path": "/mnt/my disk",
        "device": "/dev/sdb1",
        "type": "xfs",
        "read_only": True,
    }
    assert found["/data"]["device"] == "weed:/buckets"  # the last mount on a path wins
    assert S.mount_table(str(tmp_path / "nothing")) == []
    for disk in S.disks():  # this machine: real disks only, with room that adds up
        assert disk["type"] not in S.PSEUDO and disk["total"] >= disk["used"] > -1


# --- scan files of another machine ----------------------------------------------------------------


def scan_file(top: Path, target: Path, *args: str) -> Path:
    assert schijflezer.main([str(top), "-o", str(target), *args]) == 0
    return target


def test_a_scan_file_gives_the_same_tree(tmp_path, capsys):
    top = make(tmp_path / "top")
    (top / "with space 100%").mkdir()
    (top / "with space 100%" / "é ü.txt").write_bytes(b"u" * 700)
    path = scan_file(top, tmp_path / "scan.cache.gz")
    assert capsys.readouterr().out.strip() == str(path)
    text = gzip.decompress(path.read_bytes()).decode()
    assert text.startswith("[qdirstat 2.0 cache file]\n")
    assert f"D\t{top}/with%20space%20100%25\t" in text and "\tlinks:\t2\n" in text
    live = S.Reader(str(top)).run()
    with open(path, "rb") as f:
        tree = S.Loader(f).run()
    assert (tree.path, tree.source, tree.meta, tree.complete) == (str(top), "file", True, True)
    assert tree.host
    for name in ("files", "dirs", "size", "newest"):
        assert getattr(tree.root, name) == getattr(live.root, name), name
    inside = tree.find(f"{top}/with space 100%")
    row = tree.view(inside)["items"][0]
    assert (row["name"], row["bytes"], row["type"]) == ("é ü.txt", 700, "document")
    # A scan file has no names for owners: the number, and the permissions as they were
    assert row["owner"] == str(os.getuid()) and row["mode"].startswith("-rw")
    same = next(i for i in tree.view(tree.find(f"{top}/d"))["items"] if i["name"] == "same")
    assert same["links"] == 2 and same["size"] == 50_000 and "hard" in same["flags"]
    assert names(tree.listed("linked")) and tree.statistics()["counts"]["links"] == 3
    assert S.head(path) == (str(top), tree.host)


def test_the_reader_script_excludes_and_reports(tmp_path, monkeypatch, capsys):
    top = make(tmp_path / "top")
    (top / ".snapshot").mkdir()
    (top / ".snapshot" / "old").write_bytes(b"o" * 500)
    real = os.scandir

    def scandir(path):
        if str(path) == f"{top}/d/e":
            raise PermissionError(13, "Permission denied", str(path))
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    path = scan_file(top, top / "scan.cache.gz", "--exclude", ".snap*")
    monkeypatch.undo()
    assert "1 folders could not be read" in capsys.readouterr().err
    with open(path, "rb") as f:
        tree = S.Loader(f).run()
    # The excluded folder and the scan file itself are not in it
    assert tree.find(f"{top}/.snapshot") is None
    assert "scan.cache.gz" not in names(tree.view(tree.root)["items"])
    e = tree.find(f"{top}/d/e")
    assert (e.kind, e.unread) == ("denied", 1) and tree.root.unread == 1
    assert tree.unreadable(str(top)) == [f"{top}/d/e"]
    assert schijflezer.main([str(top / "nothing"), "-o", str(tmp_path / "x.gz")]) == 1


QDIRSTAT_1 = b"""[qdirstat 1.0 cache file]
# Generated by qdirstat-cache-writer
# Do not edit!
#
# Type  path            size    mtime           <optional fields>


D /srv/share\t4096\t0x65e0ce47
# Device: /dev/sda1

F\tmovie%20one.mkv\t8G\t0x65e0ce47
F\tdisk.img\t1M\t0x4ba94fed\tblocks: 16
F\ttwice\t4K\t0x4ba94fed\tlinks: 2
L\tlink\t12\t0x4ba94fed
this line is not one
D /srv/share/deep/er\t4096\t0x65e0ce47
F\tnote.txt\t10\t1700000000
F\t/srv/share/late.txt\t20\t1700000000
D /other\t4096\t0x65e0ce47
F\tnot-counted\t999\t1700000000
"""


def test_a_scan_file_of_qdirstat(tmp_path):
    tree = S.Loader(io.BytesIO(QDIRSTAT_1)).run()
    root = tree.root
    assert (tree.path, tree.meta, root.files, root.dirs) == ("/srv/share", False, 6, 2)
    view = tree.view(root)
    assert names(view["items"]) == [
        "movie one.mkv",
        "disk.img",
        "deep",
        "twice",
        "late.txt",
        "link",
    ]
    movie = view["items"][0]
    assert (movie["bytes"], movie["type"], movie["owner"], movie["mode"]) == (
        8 << 30,
        "video",
        "",
        "",
    )
    by_name = {i["name"]: i for i in view["items"]}
    # A sparse file takes its blocks, a file with two names counts half
    assert by_name["disk.img"]["size"] == 16 * 512 and by_name["disk.img"]["flags"] == ["sparse"]
    assert by_name["twice"]["size"] == 2048 and by_name["twice"]["links"] == 2
    assert by_name["link"]["kind"] == "link" and by_name["late.txt"]["bytes"] == 20
    # A folder that was never named itself is made on the way to the one below it
    assert tree.find("/srv/share/deep").files == 1
    assert names(tree.view(tree.find("/srv/share/deep/er"))["items"]) == ["note.txt"]
    assert root.size == (8 << 30) + (1 << 20) + 2048 + 12 + 10 + 20
    packed = io.BytesIO(gzip.compress(QDIRSTAT_1))
    assert S.Loader(packed).run().root.files == 6


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"just a text file\n",
        b"[qdirstat 2.0 cache file]\n",
        b"[qdirstat 2.0 cache file]\n# only a comment\n",
        b"\x1f\x8b not really gzip",
        b"[qdirstat 2.0 cache file]\nD /a 1 0 0 0755 0x1\n" + b"F " + b"x" * 40_000,
    ],
)
def test_what_is_no_scan_file_is_refused(data, tmp_path):
    with pytest.raises(S.Unknown):
        S.Loader(io.BytesIO(data)).run()
    (tmp_path / "f").write_bytes(data)
    if not data.endswith(b"x"):
        with pytest.raises(S.Unknown):
            S.head(tmp_path / "f")


def test_a_large_scan_file_keeps_exact_totals(tmp_path):
    lines = [b"[qdirstat 2.0 cache file]", b"D /top 4096 0 0 0755 0x1"]
    for i in range(300):
        lines.append(b"D /top/m%03d 4096 0 0 0755 0x1" % i)
        lines += [b"F s%d 10 0 0 0644 0x1" % j for j in range(20)]
    lines.append(b"F large.iso 3000000 0 0 0644 0x2")
    data = b"\n".join(lines) + b"\n"
    whole = S.Loader(io.BytesIO(data)).run()
    tight = S.Loader(io.BytesIO(data), budget=50).run()
    assert whole.root.held == 1 + 300 + 6001 and tight.root.held <= 50 and tight.floor > 0
    for name in ("files", "dirs", "size", "alloc"):
        assert getattr(tight.root, name) == getattr(whole.root, name), name
    assert tight.listed("largest")[0]["name"] == "large.iso"
    stop = threading.Event()
    stop.set()
    with pytest.raises(S.Unknown, match="stopped"):
        S.Loader(io.BytesIO(data), stop).run()


# --- the API --------------------------------------------------------------------------------------


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


@pytest.fixture
def admin_headers(admin):
    return admin[0]


async def get(client, headers, where="", **params):
    r = await client.get(f"{API}{where}", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def read(client, headers, **body) -> dict:
    """Reads a folder and waits for it; gives the folder as it is shown afterwards."""
    r = await client.post(f"{API}/lees", json=body, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["job"]["here"]
    for _ in range(500):
        if S.jobs.running() is None:
            break
        await anyio.sleep(0.01)
    params = {k: v for k, v in body.items() if k != "cross"}
    return await get(client, headers, **params)


async def test_reading_and_looking_around(rt, client, admin_headers, settings):
    top = make(settings.data_dir / "top")
    r = await get(client, admin_headers, root="data", path="top")
    assert (r["state"], r["job"], r["path"], r["error"]) == ("unread", None, "top", "")
    assert [x["id"] for x in r["roots"]] == ["system", "data"]
    r = await read(client, admin_headers, root="data", path="top")
    assert r["state"] == "ready" and r["folder"]["files"] == 7 and r["job"] is None
    assert r["read"]["complete"] and r["read"]["path"] == "top" and r["read"]["root"] == "data"
    assert r["read"]["source"] == "disk" and r["disk"]["total"] > 0 and r["unreadable"] == []
    assert names(r["items"])[:2] == ["d", "video.mkv"]
    # Looking around does not read again: the folder below comes from the same read
    at = r["read"]["at"]
    r = await get(client, admin_headers, root="data", path="top/d", sort="name", desc=False)
    assert r["state"] == "ready" and names(r["items"]) == ["e", "note.txt", "same"]
    assert r["read"]["at"] == at and r["read"]["path"] == "top"
    # The same folder through another root is the same read
    r = await get(client, admin_headers, root="system", path=f"{top}/d".lstrip("/"))
    assert r["state"] == "ready" and r["read"]["at"] == at
    # What is above it was not read
    assert (await get(client, admin_headers, root="data"))["state"] == "unread"
    # Reading a folder again gives a newer read for it and below it
    (top / "d" / "new.txt").write_bytes(b"n" * 100)
    r = await read(client, admin_headers, root="data", path="top/d")
    assert "new.txt" in names(r["items"]) and r["read"]["path"] == "top/d"
    r = await get(client, admin_headers, root="data", path="top/d/e")
    assert r["read"]["path"] == "top/d"
    assert (await get(client, admin_headers, root="data", path="top"))["folder"]["files"] == 7

    r = await get(client, admin_headers, "/lijst", root="data", path="top", soort="broken")
    assert names(r["items"]) == ["nowhere"]
    assert r["items"][0]["at"] == {"root": "data", "path": "top"} and r["of"]["path"] == "top"
    r = await get(client, admin_headers, "/statistiek", root="data", path="top")
    assert r["counts"]["files"] == 7 and r["of"]["full"] == str(top)
    r = await get(client, admin_headers, "/zoeken", root="data", path="top", q="*.mkv", mode="glob")
    assert names(r["items"]) == ["video.mkv"] and (r["count"], r["whole"]) == (1, True)
    r = await get(client, admin_headers, "/zoeken", root="data", path="top/d", q="note")
    assert [(i["name"], i["at"]["path"]) for i in r["items"]] == [("note.txt", "top/d")]
    r = await get(client, admin_headers, "/schijven")
    assert all(d["total"] > 0 for d in r["disks"])


async def test_only_inside_the_roots_and_only_administrators(rt, client, admin_headers, settings):
    make(settings.data_dir / "top")
    (settings.data_dir / "out").symlink_to("/etc")
    for path in ("../..", "out", "nothing", "top/video.mkv"):
        for where in ("", "/lijst", "/statistiek"):
            r = await client.get(
                f"{API}{where}", params={"root": "data", "path": path}, headers=admin_headers
            )
            assert r.status_code == 404, (where, path)
        r = await client.post(
            f"{API}/lees", json={"root": "data", "path": path}, headers=admin_headers
        )
        assert r.status_code == 404, path
    for root in ("nope", "s-000000000000", "s-../x"):
        r = await client.get(API, params={"root": root}, headers=admin_headers)
        assert r.status_code == 404, root
    # Lists and searching need a read first
    for where, params in (("/lijst", {}), ("/statistiek", {}), ("/zoeken", {"q": "x"})):
        r = await client.get(
            f"{API}{where}", params={"path": "top", **params}, headers=admin_headers
        )
        assert (r.status_code, r.json()["detail"]["code"]) == (409, "disk_not_read"), where
    other = await new_user(client, admin_headers, "kim@example.com")
    for method, where in (
        ("GET", ""),
        ("POST", "/lees"),
        ("POST", "/stop"),
        ("GET", "/lijst"),
        ("GET", "/statistiek"),
        ("GET", "/zoeken?q=x"),
        ("GET", "/schijven"),
        ("GET", "/scans"),
        ("POST", "/scans"),
        ("DELETE", "/scans/000000000000"),
        ("GET", "/script"),
    ):
        r = await client.request(method, f"{API}{where}", headers=other, json={})
        assert r.status_code == 403, (method, where)
    assert S.jobs.job is None


async def test_one_read_at_a_time_and_stopping(rt, client, admin_headers, settings):
    make(settings.data_dir / "top")
    (settings.data_dir / "other").mkdir()
    blocker = threading.Event()

    class Slow(S.Reader):
        def run(self):
            blocker.wait(10)
            return super().run()

    job = S.jobs.start("disk", f"{settings.data_dir}/top", Slow(f"{settings.data_dir}/top"))
    try:
        r = await get(client, admin_headers, root="data", path="top/d")
        assert r["state"] == "reading" and r["job"]["here"] and r["job"]["files"] == 0
        r = await get(client, admin_headers, root="data", path="other")
        assert r["state"] == "unread" and not r["job"]["here"]
        r = await client.post(
            f"{API}/lees", json={"root": "data", "path": "other"}, headers=admin_headers
        )
        assert (r.status_code, r.json()["detail"]["code"]) == (409, "disk_scan_busy")
        # The same folder again joins the read that runs
        r = await client.post(
            f"{API}/lees", json={"root": "data", "path": "top"}, headers=admin_headers
        )
        assert r.status_code == 200 and S.jobs.job is job
        r = await client.post(f"{API}/stop", headers=admin_headers)
        assert r.status_code == 200 and job.stop.is_set()
    finally:
        blocker.set()
    job.thread.join(10)
    r = await get(client, admin_headers, root="data", path="top")
    # What was read until the stop stays, and says that it is not everything
    assert r["state"] == "ready" and r["job"] is None
    assert (r["read"]["complete"], r["read"]["reason"], r["folder"]["kind"]) == (
        False,
        "stopped",
        "part",
    )


async def test_what_is_no_disk_is_not_read(rt, client, admin_headers, settings, monkeypatch):
    """/proc and the like: a view on the system, with sizes that mean nothing."""
    (settings.data_dir / "proc" / "1").mkdir(parents=True)
    table = [
        {"path": "/", "type": "ext4"},
        {"path": f"{settings.data_dir}/proc", "type": "proc"},
    ]
    monkeypatch.setattr(S, "mount_table", lambda: table)
    for path in ("proc", "proc/1"):
        r = await client.post(
            f"{API}/lees", json={"root": "data", "path": path}, headers=admin_headers
        )
        assert (r.status_code, r.json()["detail"]["code"]) == (409, "disk_not_a_disk")
    assert S.jobs.job is None
    assert S.fs_of({"/": "ext4", "/mnt": "zfs", "/mnt/a": "nfs4"}, "/mnt/ab") == "zfs"
    assert S.fs_of({}, "/x") == ""


async def test_the_settings_of_the_plugin(
    rt, client, admin_headers, settings, monkeypatch, tmp_path
):
    top = make(settings.data_dir / "top")
    extra = tmp_path / "extra"
    extra.mkdir()
    (extra / "f").write_bytes(b"x" * 10)
    chosen = {"scan_minutes": 30, "exclude": "e", "extra_roots": f"{extra}, /does/not/exist"}
    monkeypatch.setattr(R, "options", lambda: chosen)
    r = await read(client, admin_headers, root="data", path="top")
    d = await get(client, admin_headers, root="data", path="top/d")
    e = next(i for i in d["items"] if i["name"] == "e")
    assert e["kind"] == "skipped" and r["folder"]["files"] == 6
    roots = {x["id"]: x for x in r["roots"]}
    assert roots["extra1"] == {"id": "extra1", "path": str(extra), "kind": "extra", "name": ""}
    r = await read(client, admin_headers, root="extra1")
    assert names(r["items"]) == ["f"] and r["full"] == str(extra)
    # A time limit that is over at once: the read says so
    chosen["scan_minutes"] = 1e-9
    r = await read(client, admin_headers, root="data", path="top/d")
    assert (r["read"]["complete"], r["read"]["reason"]) == (False, "time")
    assert top.exists()


async def test_another_machine_through_a_scan_file(rt, client, admin_headers, settings, tmp_path):
    top = make(tmp_path / "nas")
    data = scan_file(top, tmp_path / "scan.cache.gz").read_bytes()
    r = await client.post(f"{API}/scans", content=data, headers=admin_headers)
    assert r.status_code == 201, r.text
    meta = r.json()
    root = meta["root"]
    assert meta["path"] == str(top) and meta["bytes"] == len(data) and meta["name"] == meta["host"]
    assert root == f"s-{meta['id']}"
    listed = await get(client, admin_headers, "/scans")
    assert [m["id"] for m in listed["items"]] == [meta["id"]]
    r = await get(client, admin_headers, root=root)
    assert r["state"] == "unread" and r["roots"][-1] == {
        "id": root,
        "path": str(top),
        "kind": "scan",
        "name": meta["name"],
    }
    r = await read(client, admin_headers, root=root)
    assert r["state"] == "ready" and r["folder"]["files"] == 7 and r["disk"] is None
    assert r["read"]["source"] == "file" and r["read"]["host"] == meta["host"]
    r = await get(client, admin_headers, root=root, path="d/e")
    assert names(r["items"]) == ["big"] and r["path"] == "d/e"
    r = await get(client, admin_headers, "/zoeken", root=root, q="big")
    assert r["items"][0]["at"] == {"root": root, "path": "d/e"}
    for path in ("..", "d/../../x", "nothing"):
        r = await client.get(API, params={"root": root, "path": path}, headers=admin_headers)
        assert r.status_code in (404, 200), path
        assert r.status_code == 404 or r.json()["state"] == "unread", path
    # With a name of your own, and what is no scan file is refused and leaves nothing behind
    r = await client.post(
        f"{API}/scans", params={"name": "NAS kelder"}, content=data, headers=admin_headers
    )
    assert r.json()["name"] == "NAS kelder"
    r = await client.post(f"{API}/scans", content=b"hello", headers=admin_headers)
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "disk_scan_file")
    store = R._store(settings)
    assert sorted(p.suffix for p in store.iterdir()) == [".json", ".json", ".scan", ".scan"]
    r = await client.delete(f"{API}/scans/{meta['id']}", headers=admin_headers)
    assert r.status_code == 204
    assert (await client.get(API, params={"root": root}, headers=admin_headers)).status_code == 404
    assert (
        await client.delete(f"{API}/scans/{meta['id']}", headers=admin_headers)
    ).status_code == 404
    assert len(list(store.iterdir())) == 2 and S.jobs.cover(root, str(top)) is None


async def test_scan_files_have_a_limit(rt, client, admin_headers, tmp_path, monkeypatch):
    data = scan_file(make(tmp_path / "nas"), tmp_path / "scan.cache.gz").read_bytes()
    monkeypatch.setattr(R, "SCANS", 1)
    assert (
        await client.post(f"{API}/scans", content=data, headers=admin_headers)
    ).status_code == 201
    r = await client.post(f"{API}/scans", content=data, headers=admin_headers)
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "disk_scan_files_full")
    monkeypatch.setattr(R, "SCANS", 5)
    monkeypatch.setattr(R, "SCAN_BYTES", 100)
    r = await client.post(f"{API}/scans", content=data, headers=admin_headers)
    assert (r.status_code, r.json()["detail"]["code"]) == (413, "too_large")


async def test_a_scan_file_that_is_cut_off_says_so(rt, client, admin_headers, tmp_path):
    data = scan_file(make(tmp_path / "nas"), tmp_path / "scan.cache.gz").read_bytes()
    r = await client.post(f"{API}/scans", content=data[: len(data) - 40], headers=admin_headers)
    assert r.status_code == 201, r.text  # the start is fine; reading it finds the end missing
    root = r.json()["root"]
    r = await read(client, admin_headers, root=root)
    assert (r["state"], r["error"]) == ("unread", "unknown")


async def test_the_script_is_handed_out_as_it_is(rt, client, admin_headers):
    r = await client.get(f"{API}/script", headers=admin_headers)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/x-python")
    assert r.headers["content-disposition"] == 'attachment; filename="hcx-diskscan.py"'
    assert r.text == await anyio.Path(schijflezer.__file__).read_text()
    # It runs on another machine: nothing of the platform, and no syntax of a newer Python
    assert "from app" not in r.text and "import app" not in r.text
    assert ":=" not in r.text and "match " not in r.text
    assert stat.S_IMODE(os.stat(schijflezer.__file__).st_mode) & 0o111 == 0
