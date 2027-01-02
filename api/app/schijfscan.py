"""Reading a disk for Disk usage (plugin `schijfgebruik`, docs/schijfgebruik.md), like QDirStat.

A folder is read once, in a thread, into a tree that stays in memory. Looking around in it
afterwards (opening folders, sorting, searching, the lists and the statistics) costs nothing and
never touches the disk again. Two sources fill the same tree:

- `Reader`: a folder on the disk of this server;
- `load`: a scan file made on another machine (the QDirStat cache format, `app/schijflezer.py`
  writes one), so a server can be looked at without any access to it.

Nothing is ever written or removed here, and only names and sizes are read, never what is in a
file. To keep the memory bounded a tree holds at most BUDGET folders and files: above that the
smallest ones are added up per folder (`more`), so the totals stay exact and the large things
stay visible. Reading that folder on its own shows them again.

Sizes: `alloc` is what the disk loses (allocated blocks; a file with several hard links counts
for its share, like QDirStat does), `size` is the length of the files."""

from __future__ import annotations

import fnmatch
import grp
import gzip
import heapq
import os
import pwd
import re
import stat
import struct
import threading
import time
from bisect import bisect_right
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import IO, Any
from urllib.parse import unquote_to_bytes

from app import mime
from app.config import Settings

# The types of the platform (mime.ftype), and one of its own: on a server, archives and disk
# images are often what fills a disk
TYPES = ("image", "video", "audio", "pdf", "document", "spreadsheet", "presentation", "archive")
TYPES += ("other",)
OTHER = len(TYPES) - 1
ARCHIVE = TYPES.index("archive")
# Extensions the platform has no type for and that are an archive or a disk image
IMAGES = frozenset(
    "apk cab cpio deb dmg img iso lz4 lzma lzo qcow2 rpm sqfs squashfs tbz2 txz tzst vdi vhd vhdx "
    "vma vmdk wim".split()
)
BUDGET = 500_000  # folders and files of one tree that stay apart
FLOOR = 64 * 1024  # the first size below which things are added up, once over the budget
MAX_FLOOR = 1 << 50
DEEP = 200  # below this depth a folder is listed at once, to keep few folders open
PAGE = 200  # entries of one folder per request
NESTED = 60  # entries inside an entry, for the map
MAP_BLOCKS = 2500
MAP_DEPTH = 6
MAP_SHARE = 0.001  # the part of what is shown that a block inside another must have
TOP = 300  # entries of a list (largest, newest, ...)
FOUND = 500  # results of one search
EXTS = 3000  # extensions that are counted apart
UNREADABLE = 1000  # paths that are remembered
SIZES = (0, 1, 1 << 10, 1 << 12, 1 << 14, 1 << 16, 1 << 18, 1 << 20, 1 << 22, 1 << 24, 1 << 26)
SIZES += (1 << 28, 1 << 30, 1 << 32, 1 << 34, 1 << 36)
# File systems that are no disk: never entered, also not when other disks are read too
PSEUDO = frozenset(
    "autofs binfmt_misc bpf cgroup cgroup2 configfs debugfs devpts devtmpfs efivarfs fusectl "
    "hugetlbfs mqueue nsfs proc pstore rpc_pipefs securityfs selinuxfs sysfs tracefs".split()
)
_SIZES_END = (*SIZES[1:], None)
HARD, BROKEN, SPARSE = 1, 2, 4  # flags of a file
SPARSE_GAP = 64 * 1024

_REC = struct.Struct("<QQqIIHHBH")  # size, alloc, mtime, uid, gid, mode, links, flags, len(name)
_SUMS = struct.Struct(f"<{len(TYPES)}Q")
_U64 = (1 << 64) - 1
# A file as it is kept: (name, size, alloc, mtime, uid, gid, mode, links, flags)
Record = tuple[str, int, int, int, int, int, int, int, int]


class Busy(Exception):
    """Another folder is being read."""


class Unknown(Exception):
    """Not a scan file, or one that cannot be read."""


def pack(records: list[Record]) -> bytes:
    out = bytearray()
    for name, size, alloc, mtime, uid, gid, mode, links, flags in records:
        raw = name.encode("utf-8", "surrogateescape")[:0xFFFF]
        out += _REC.pack(
            min(size, _U64),
            min(alloc, _U64),
            max(-(1 << 62), min(mtime, 1 << 62)),
            uid & 0xFFFFFFFF,
            gid & 0xFFFFFFFF,
            mode & 0xFFFF,
            min(links, 0xFFFF),
            flags & 0xFF,
            len(raw),
        )
        out += raw
    return bytes(out)


def unpack(data: bytes | bytearray | None) -> Iterator[Record]:
    at, end, head = 0, len(data or b""), _REC.size
    while at < end:
        size, alloc, mtime, uid, gid, mode, links, flags, n = _REC.unpack_from(data, at)
        at += head
        name = bytes(data[at : at + n]).decode("utf-8", "surrogateescape")
        yield name, size, alloc, mtime, uid, gid, mode, links, flags
        at += n


_types: dict[str, int] = {}


def type_of(name: str) -> int:
    """The type of a file by its extension, as a place in TYPES."""
    dot = name.rfind(".")
    if dot <= 0:
        return OTHER
    ext = name[dot + 1 :].lower()
    found = _types.get(ext)
    if found is None:
        found = OTHER
        if ext in IMAGES:
            found = ARCHIVE
        elif 0 < len(ext) <= 12:
            guess = mime.by_name("x." + ext)
            kind = "archive" if mime.category(guess) == "archive" else mime.ftype(guess)
            found = TYPES.index(kind) if kind in TYPES else OTHER
        if len(_types) < EXTS:
            _types[ext] = found
    return found


def shown(name: str) -> str:
    """A name as text that can travel: bytes that are no UTF-8 become a replacement sign."""
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
    return name


class Dir:
    """A folder of a tree. The totals are of everything in it, also below.

    kind: dir (read) | part (reading stopped in it) | mount (another disk; read when `own` is
    set) | denied (could not be read) | skipped (left out by a rule)."""

    __slots__ = (
        "name",
        "kind",
        "size",
        "alloc",
        "files",
        "dirs",
        "newest",
        "mode",
        "uid",
        "gid",
        "mtime",
        "own",
        "nown",
        "children",
        "more",
        "unread",
        "types",
        "held",
    )

    def __init__(
        self,
        name: str,
        kind: str = "dir",
        mode: int = stat.S_IFDIR,
        uid: int = 0,
        gid: int = 0,
        mtime: int = 0,
        alloc: int = 0,
    ) -> None:
        self.name = name
        self.kind = kind
        self.size = 0
        self.alloc = alloc
        self.files = 0
        self.dirs = 0
        self.newest = mtime
        self.mode = mode
        self.uid = uid
        self.gid = gid
        self.mtime = mtime
        self.own: bytes | bytearray | None = None  # the files directly in it, packed
        self.nown = 0
        self.children: list[Dir] | None = None
        self.more: list[int] | None = None  # [entries, size, alloc] that were added up
        self.unread = 0  # folders at or below it that could not be read
        self.types: bytes | None = None  # alloc per type of the files below, packed
        self.held = 1  # folders and files kept at or below it

    @property
    def read(self) -> bool:
        return self.own is not None

    def add(self, child: Dir) -> None:
        if self.children is None:
            self.children = []
        self.children.append(child)

    def absorb(self, c: Dir, types: list[int]) -> None:
        """Adds the totals of a folder in it to its own; `types` collects the space per type."""
        self.size += c.size
        self.alloc += c.alloc
        self.files += c.files
        self.dirs += c.dirs + 1
        self.unread += c.unread
        if c.newest > self.newest:
            self.newest = c.newest
        if c.types:
            for i, v in enumerate(_SUMS.unpack(c.types)):
                types[i] += v

    def close(self, types: list[int]) -> None:
        """Everything in it is known: `types` has the space per type of all files below."""
        self.types = _SUMS.pack(*(min(v, _U64) for v in types)) if any(types) else None
        self.held = 1 + self.nown + sum(c.held for c in self.children or ())

    def fold(self, floor: int, busy: frozenset[int] | set[int] = frozenset()) -> int:
        """Adds up what is smaller than the floor; returns how many entries that frees."""
        freed = 0
        more = self.more
        if self.children:
            keep = []
            for c in self.children:
                if c.kind == "dir" and c.alloc < floor and c.size < floor and id(c) not in busy:
                    more = more or [0, 0, 0]
                    more[0] += 1
                    more[1] += c.size
                    more[2] += c.alloc
                    freed += c.held
                else:
                    keep.append(c)
            if len(keep) != len(self.children):
                self.children = keep or None
        if self.nown:
            keep_files = []
            for r in unpack(self.own):
                if r[1] < floor and r[2] < floor:
                    more = more or [0, 0, 0]
                    more[0] += 1
                    more[1] += r[1]
                    more[2] += r[2]
                else:
                    keep_files.append(r)
            if len(keep_files) != self.nown:
                freed += self.nown - len(keep_files)
                packed = pack(keep_files)
                self.own = bytearray(packed) if isinstance(self.own, bytearray) else packed
                self.nown = len(keep_files)
        self.more = more
        self.held -= freed
        return freed


class Top:
    """The entries with the largest key."""

    __slots__ = ("size", "heap", "least", "n")

    def __init__(self, size: int = TOP) -> None:
        self.size = size
        self.heap: list[tuple[int, int, Any]] = []
        self.least = -(1 << 70)
        self.n = 0

    def add(self, key: int, item: Any) -> None:
        self.n += 1
        if len(self.heap) < self.size:
            heapq.heappush(self.heap, (key, -self.n, item))
            if len(self.heap) == self.size:
                self.least = self.heap[0][0]
        else:
            heapq.heapreplace(self.heap, (key, -self.n, item))
            self.least = self.heap[0][0]

    def items(self) -> list[Any]:
        return [item for _, _, item in sorted(self.heap, reverse=True)]


def _month(day: int) -> int:
    at = time.gmtime(max(0, min(day, 200_000)) * 86400)
    return at.tm_year * 12 + at.tm_mon - 1


class Stats:
    """What is counted over a whole tree while it is read: per extension, per month, per size, and
    the lists. A file is (folder, name, size, alloc, mtime, links, flags, mode)."""

    def __init__(self) -> None:
        self.ext: dict[str, list[int]] = {}  # extension → [files, size, alloc]
        self.months: dict[int, list[int]] = {}  # year * 12 + month → [files, alloc]
        self.sizes = [[0, 0] for _ in SIZES]  # per size class → [files, alloc]
        self.largest = Top()
        self.newest = Top()
        self.oldest = Top()
        self.linked = Top()
        self.sparse = Top()
        self.broken: list[Any] = []
        self.unreadable: list[str] = []
        self.unread = 0
        self.links = 0  # symbolic links
        self.special = 0  # devices, pipes, sockets
        self.hard = 0  # files with several hard links
        self.empty = 0
        self._days: dict[int, int] = {}

    def file(
        self,
        folder: str,
        name: str,
        size: int,
        alloc: int,
        mtime: int,
        links: int,
        flags: int,
        mode: int,
    ) -> None:
        dot = name.rfind(".")
        ext = name[dot + 1 :].lower() if 0 < dot and len(name) - dot <= 13 else ""
        if " " in ext:
            ext = ""
        e = self.ext.get(ext)
        if e is None:
            if len(self.ext) >= EXTS:
                e = self.ext.setdefault("*", [0, 0, 0])
            else:
                e = self.ext[ext] = [0, 0, 0]
        e[0] += 1
        e[1] += size
        e[2] += alloc
        day = mtime // 86400
        month = self._days.get(day)
        if month is None:
            month = self._days[day] = _month(day)
        m = self.months.get(month)
        if m is None:
            m = self.months[month] = [0, 0]
        m[0] += 1
        m[1] += alloc
        c = self.sizes[bisect_right(SIZES, size) - 1]
        c[0] += 1
        c[1] += alloc
        item = None
        if alloc > self.largest.least:
            item = (folder, name, size, alloc, mtime, links, flags, mode)
            self.largest.add(alloc, item)
        if mtime > self.newest.least:
            item = item or (folder, name, size, alloc, mtime, links, flags, mode)
            self.newest.add(mtime, item)
        if mtime > 0 and -mtime > self.oldest.least:
            item = item or (folder, name, size, alloc, mtime, links, flags, mode)
            self.oldest.add(-mtime, item)
        kind = stat.S_IFMT(mode)
        if kind == stat.S_IFREG:
            if not size:
                self.empty += 1
            if links > 1:
                self.hard += 1
                if size > self.linked.least:
                    item = item or (folder, name, size, alloc, mtime, links, flags, mode)
                    self.linked.add(size, item)
            if flags & SPARSE and size - alloc > self.sparse.least:
                item = item or (folder, name, size, alloc, mtime, links, flags, mode)
                self.sparse.add(size - alloc, item)
        elif kind == stat.S_IFLNK:
            self.links += 1
            if flags & BROKEN and len(self.broken) < TOP:
                self.broken.append((folder, name, size, alloc, mtime, links, flags, mode))
        else:
            self.special += 1

    def denied(self, path: str) -> None:
        self.unread += 1
        if len(self.unreadable) < UNREADABLE:
            self.unreadable.append(path)


def _join(folder: str, name: str) -> str:
    return f"{folder.rstrip('/')}/{name}"


_names: dict[tuple[str, int], str] = {}


def who(kind: str, number: int) -> str:
    """The name of a user ("u") or group ("g") on this server; the number when it has none."""
    key = (kind, number)
    found = _names.get(key)
    if found is None:
        try:
            found = pwd.getpwuid(number).pw_name if kind == "u" else grp.getgrgid(number).gr_name
        except (KeyError, OverflowError, OSError):
            found = str(number)
        if len(_names) < 10_000:
            _names[key] = found
    return found


class Tree:
    """A folder that was read, with everything below it."""

    def __init__(self, path: str, root: Dir, source: str = "disk") -> None:
        self.path = path  # the folder that was read
        self.root = root
        self.source = source  # disk | file (a scan file of another machine)
        self.stats = Stats()
        self.complete = True
        self.reason = ""  # stopped | time, when not complete
        self.floor = 0
        self.cross = False
        self.at = time.time()
        self.seconds = 0.0
        self.used = time.monotonic()
        self.host = ""  # of a scan file: where it was made
        self.meta = True  # owners and permissions are known (not in a scan file of format 1.0)

    # --- finding ---

    def covers(self, path: str) -> bool:
        return within(self.path, path)

    def find(self, path: str) -> Dir | None:
        """The folder with this full path, when it is in the tree."""
        if not self.covers(path):
            return None
        here = self.root
        rest = below(self.path, path)
        for part in rest.split("/") if rest else ():
            for c in here.children or ():
                if c.name == part or shown(c.name) == part:
                    here = c
                    break
            else:
                return None
        return here

    def prune(self, floor: int, busy: frozenset[int] | set[int] = frozenset()) -> int:
        """Adds up everything below the floor; returns how many entries the tree still holds."""
        self.floor = floor
        order, todo = [], [self.root]
        while todo:
            d = todo.pop()
            order.append(d)
            if d.children:
                todo.extend(d.children)
        for d in reversed(order):  # folders before the folder they are in
            d.fold(floor, busy)
            d.held = 1 + d.nown + sum(c.held for c in d.children or ())
        return self.root.held

    # --- showing ---

    def _owner(self, kind: str, number: int) -> str:
        if not self.meta:
            return ""
        return who(kind, number) if self.source == "disk" else str(number)

    def _dir(self, d: Dir) -> dict[str, Any]:
        return {
            "name": shown(d.name),
            "kind": d.kind if d.kind != "mount" or not d.read else "dir",
            "mount": d.kind == "mount",
            "type": TYPES[_main(d)],
            "size": d.alloc,
            "bytes": d.size,
            "files": d.files,
            "dirs": d.dirs,
            "modified": d.newest,
            "owner": self._owner("u", d.uid),
            "group": self._owner("g", d.gid),
            "mode": stat.filemode(d.mode) if self.meta else "",
            "links": 0,
            "flags": [],
            "unread": d.unread,
        }

    def _file(self, r: Record) -> dict[str, Any]:
        name, size, alloc, mtime, uid, gid, mode, links, flags = r
        kind = stat.S_IFMT(mode)
        return {
            "name": shown(name),
            "kind": "file" if kind == stat.S_IFREG else "link" if kind == stat.S_IFLNK else "other",
            "mount": False,
            "type": TYPES[type_of(name) if kind == stat.S_IFREG else OTHER],
            "size": alloc,
            "bytes": size,
            "files": 1,
            "dirs": 0,
            "modified": mtime,
            "owner": self._owner("u", uid),
            "group": self._owner("g", gid),
            "mode": stat.filemode(mode) if self.meta else "",
            "links": links if links > 1 else 0,
            "flags": [name for bit, name in _FLAGS if flags & bit],
            "unread": 0,
        }

    def rows(self, d: Dir, sort: str = "size", desc: bool = True) -> list[Dir | Record]:
        """The folders and files directly in a folder, in the order asked for; what is equal
        stays in the order of the names."""
        found: list[Dir | Record] = [*(d.children or ()), *unpack(d.own)]
        found.sort(key=_KEYS["name"])
        if sort == "name":
            if desc:
                found.reverse()
        else:
            found.sort(key=_KEYS.get(sort, _KEYS["size"]), reverse=desc)
        return found

    def _block(self, x: Dir | Record) -> dict[str, Any]:
        if isinstance(x, Dir):
            return {
                "name": shown(x.name),
                "kind": "dir",
                "type": TYPES[_main(x)],
                "size": x.alloc,
                "files": x.files,
            }
        regular = stat.S_IFMT(x[6]) == stat.S_IFREG
        return {
            "name": shown(x[0]),
            "kind": "file",
            "type": TYPES[type_of(x[0]) if regular else OTHER],
            "size": x[2],
            "files": 1,
        }

    def nest(self, d: Dir, least: int, depth: int, left: list[int]) -> list[dict[str, Any]]:
        """What is in a folder as blocks for the map: only what is at least `least` large, and
        folders that are large enough again show what is in them."""
        found: list[tuple[int, Dir | Record]] = [
            (c.alloc, c) for c in d.children or () if c.alloc >= least
        ]
        found += [(r[2], r) for r in unpack(d.own) if r[2] >= least]
        found.sort(key=lambda x: -x[0])
        out = []
        for alloc, x in found[:NESTED]:
            if left[0] <= 0:
                break
            left[0] -= 1
            block = self._block(x)
            if isinstance(x, Dir) and depth < MAP_DEPTH and x.read and alloc >= 4 * least:
                block["children"] = self.nest(x, least, depth + 1, left)
            out.append(block)
        return out

    def view(
        self, d: Dir, sort: str = "size", desc: bool = True, offset: int = 0
    ) -> dict[str, Any]:
        """One folder: its own numbers, a page of what is in it and the blocks for the map."""
        self.used = time.monotonic()
        rows = self.rows(d, sort, desc)
        largest = rows if sort == "size" and desc else self.rows(d)
        left = [MAP_BLOCKS]
        least = max(1, int(d.alloc * MAP_SHARE))
        blocks = []
        for x in largest[:PAGE]:
            block = self._block(x)
            if isinstance(x, Dir) and x.read and x.alloc >= 4 * least:
                block["children"] = self.nest(x, least, 2, left)
            blocks.append(block)
        types = _SUMS.unpack(d.types) if d.types else ()
        return {
            "folder": self._dir(d),
            "items": [
                self._dir(x) if isinstance(x, Dir) else self._file(x)
                for x in rows[offset : offset + PAGE]
            ],
            "count": len(rows),
            "offset": offset,
            "more": {"count": d.more[0], "bytes": d.more[1], "size": d.more[2]} if d.more else None,
            "map": blocks,
            "types": [
                {"key": TYPES[i], "size": v}
                for i, v in sorted(enumerate(types), key=lambda x: -x[1])
                if v
            ],
        }

    # --- lists, statistics and searching ---

    def listed(self, which: str) -> list[dict[str, Any]]:
        """One of the lists over the whole tree: largest, newest, oldest, linked, sparse, broken."""
        self.used = time.monotonic()
        source = getattr(self.stats, which)
        items = source.items() if isinstance(source, Top) else list(source)
        out = []
        for folder, name, size, alloc, mtime, links, flags, mode in items:
            row = self._file((name, size, alloc, mtime, 0, 0, mode, links, flags))
            row["folder"] = shown(folder)
            out.append({k: row[k] for k in _LISTED})
        return out

    def statistics(self) -> dict[str, Any]:
        self.used = time.monotonic()
        s = self.stats
        ext = sorted(s.ext.items(), key=lambda x: (-x[1][2], -x[1][1], x[0]))
        years: dict[int, list[int]] = {}
        for month, (files, alloc) in s.months.items():
            y = years.setdefault(month // 12, [0, 0])
            y[0] += files
            y[1] += alloc
        return {
            "extensions": [
                {"key": k, "files": v[0], "bytes": v[1], "size": v[2]} for k, v in ext[:PAGE]
            ],
            "extension_count": len(ext),
            "years": [
                {"key": str(y), "files": v[0], "size": v[1]} for y, v in sorted(years.items())
            ],
            "months": [
                {"key": f"{m // 12}-{m % 12 + 1:02d}", "files": v[0], "size": v[1]}
                for m, v in sorted(s.months.items())
            ],
            "sizes": [
                {
                    "from": SIZES[i],
                    "to": SIZES[i + 1] if i + 1 < len(SIZES) else None,
                    "files": v[0],
                    "size": v[1],
                }
                for i, v in enumerate(s.sizes)
                if v[0]
            ],
            "counts": {
                "files": self.root.files,
                "dirs": self.root.dirs,
                "links": s.links,
                "special": s.special,
                "hard": s.hard,
                "empty": s.empty,
                "unread": self.root.unread,
            },
        }

    def unreadable(self, path: str) -> list[str]:
        """The folders at or below `path` that could not be read (the first UNREADABLE)."""
        base = path.rstrip("/") + "/"
        return [shown(p) for p in self.stats.unreadable if p == path or p.startswith(base)]

    def search(
        self,
        d: Dir,
        path: str,
        match: Callable[[str], bool],
        what: str = "all",
        seconds: float = 20.0,
    ) -> tuple[list[dict[str, Any]], int, bool]:
        """Folders and files at or below a folder whose name matches: the largest FOUND of them,
        how many there are, and whether everything was looked at."""
        self.used = time.monotonic()
        found = Top(FOUND)
        until = time.monotonic() + seconds
        whole = True
        todo = [(d, path)]
        seen = 0
        while todo:
            here, at = todo.pop()
            seen += 1
            if not seen & 255 and time.monotonic() > until:
                whole = False
                break
            for c in here.children or ():
                if what != "files" and match(c.name):
                    found.add(c.alloc, (at, c))
                todo.append((c, _join(at, c.name)))
            if what != "dirs" and here.nown:
                for r in unpack(here.own):
                    if match(r[0]):
                        found.add(r[2], (at, r))
        out = []
        for at, x in found.items():
            row = self._dir(x) if isinstance(x, Dir) else self._file(x)
            row["folder"] = shown(at)
            out.append(row)
        return out, found.n, whole


def _main(d: Dir) -> int:
    """The type that takes the most space in a folder."""
    if not d.types:
        return OTHER
    sums = _SUMS.unpack(d.types)
    return max(range(len(sums)), key=lambda i: sums[i])


_FLAGS = ((HARD, "hard"), (BROKEN, "broken"), (SPARSE, "sparse"))
_KEYS: dict[str, Callable[[Any], Any]] = {
    "name": lambda x: (x.name if isinstance(x, Dir) else x[0]).casefold(),
    "size": lambda x: x.alloc if isinstance(x, Dir) else x[2],
    "bytes": lambda x: x.size if isinstance(x, Dir) else x[1],
    "files": lambda x: x.files if isinstance(x, Dir) else 1,
    "dirs": lambda x: x.dirs if isinstance(x, Dir) else -1,
    "modified": lambda x: x.newest if isinstance(x, Dir) else x[3],
    "owner": lambda x: x.uid if isinstance(x, Dir) else x[4],
}
SORTS = tuple(_KEYS)
_LISTED = ("name", "folder", "kind", "type", "size", "bytes", "modified", "links", "flags")


def matcher(text: str, mode: str = "contains") -> Callable[[str], bool]:
    """What decides whether a name matches: contains, starts (begins with), exact, or glob (* for
    any text, ? for one character). Capitals do not matter."""
    needle = text.casefold()
    if mode == "glob":
        found = re.compile(fnmatch.translate(text), re.IGNORECASE).match
        return lambda name: found(name) is not None
    if mode == "starts":
        return lambda name: name.casefold().startswith(needle)
    if mode == "exact":
        return lambda name: name.casefold() == needle
    return lambda name: needle in name.casefold()


# --- what may be looked into ----------------------------------------------------------------------


class NotAllowed(Exception):
    """Not one of the roots, or a folder outside it."""


def roots(settings: Settings, extra: str = "") -> dict[str, str]:
    """What an administrator may look into: the system disk, the data, the NAS folder, and the
    folders that were added in the settings of the plugin (one per line or separated by commas).
    As real paths; a folder that is not there is left out."""
    found = {"system": "/", "data": os.path.realpath(settings.data_dir)}
    if settings.nas_dir and os.path.isdir(settings.nas_dir):
        found["nas"] = os.path.realpath(settings.nas_dir)
    n = 0
    for path in re.split(r"[\n,;]+", extra or ""):
        path = path.strip()
        if path.startswith("/") and os.path.isdir(path):
            n += 1
            found[f"extra{n}"] = os.path.realpath(path)
    return found


def inside(base: str, path: str) -> str:
    """The folder `path` below `base` as a real path; NotAllowed when it lies outside it (also
    through a symbolic link) or is no folder. `path` may hold names as they are shown."""
    full = os.path.realpath(os.path.join(base, path.lstrip("/")))
    if "\ufffd" in path and not os.path.isdir(full):
        full = os.path.realpath(_on_disk(base, path))
    if not Path(full).is_relative_to(base) or not os.path.isdir(full):
        raise NotAllowed
    return full


def _on_disk(base: str, path: str) -> str:
    """A path below `base` with names as they are shown (U+FFFD where a name is no UTF-8), with
    the names as they are on the disk."""
    here = base
    for part in path.strip("/").split("/"):
        step = os.path.join(here, part)
        if "\ufffd" in part and not os.path.lexists(step):
            try:
                with os.scandir(here) as found:
                    step = next((e.path for e in found if shown(e.name) == part), step)
            except OSError:
                pass
        here = step
    return here


def within(base: str, path: str) -> bool:
    """`path` is `base` or lies below it."""
    return path == base or path.startswith(base.rstrip("/") + "/")


def below(base: str, path: str) -> str:
    """`path` as seen from `base`: "" for the folder itself."""
    return "" if path == base else path[len(base.rstrip("/")) + 1 :]


# --- reading a folder on this server --------------------------------------------------------------


def skipper(rules: str) -> Callable[[str, str], bool] | None:
    """The exclude rules of the administrator: one per line or separated by commas. A rule with a
    slash is compared with the whole path, another one with the name of the folder; * and ? work."""
    names, paths = [], []
    for rule in re.split(r"[\n,;]+", rules or ""):
        rule = rule.strip()
        if rule:
            (paths if "/" in rule else names).append(fnmatch.translate(rule.rstrip("/") or "/"))
    if not names and not paths:
        return None
    by_name = re.compile("|".join(names)) if names else None
    by_path = re.compile("|".join(paths)) if paths else None

    def skip(name: str, path: str) -> bool:
        return bool((by_name and by_name.match(name)) or (by_path and by_path.match(path)))

    return skip


class _Frame:
    __slots__ = ("dir", "path", "dev", "blocks", "scan", "it", "records", "types", "blocked")

    def __init__(self, d: Dir, path: str, dev: int, blocks: bool) -> None:
        self.dir = d
        self.path = path
        self.dev = dev
        self.blocks = blocks  # the file system says how many blocks a file takes
        self.scan: Any = None
        self.it: Iterator[os.DirEntry[str]] = iter(())
        self.records: list[Record] = []
        self.types = [0] * len(TYPES)
        self.blocked = False


class Reader:
    """Reads one folder with everything below it, without following links. Another disk is only
    entered with `cross`. `files`, `dirs`, `bytes` and `now` tell how far it is."""

    def __init__(
        self,
        path: str,
        stop: threading.Event | None = None,
        limit_s: float = 0.0,
        skip: Callable[[str, str], bool] | None = None,
        cross: bool = False,
        budget: int = BUDGET,
        mounts: dict[str, str] | None = None,
    ) -> None:
        self.path = path
        self.stop = stop or threading.Event()
        self.until = time.monotonic() + limit_s if limit_s > 0 else float("inf")
        self.skip = skip
        self.cross = cross
        self.budget = budget
        self.mounts = mounts or {}
        self.complete = True
        self.reason = ""
        self.files = self.dirs = self.bytes = self.lengths = 0
        self.now = path
        self.kept = 1
        self.count = 0
        self.tree: Tree | None = None

    def late(self) -> bool:
        if self.complete:
            if self.stop.is_set():
                self.complete, self.reason = False, "stopped"
            elif time.monotonic() > self.until:
                self.complete, self.reason = False, "time"
        return not self.complete

    def run(self) -> Tree:
        started = time.monotonic()
        info = os.lstat(self.path)
        root = _folder(self.path, info)
        tree = self.tree = Tree(self.path, root)
        tree.cross = self.cross
        stack: list[_Frame] = []
        self._enter(root, self.path, info, stack)
        while stack and not self.late():
            frame = stack[-1]
            if self._walk(frame, stack) or not self.complete:
                continue  # entered a folder in it, or stopped in the middle of this one
            stack.pop()
            self._finish(frame, stack[-1] if stack else None)
            if self.kept > self.budget and tree.floor < MAX_FLOOR:
                self._raise(stack)
        while stack:  # stopped: what was read so far still adds up
            frame = stack.pop()
            if frame.dir.kind == "dir":
                frame.dir.kind = "part"
            self._finish(frame, stack[-1] if stack else None)
        tree.complete, tree.reason = self.complete, self.reason
        tree.seconds = time.monotonic() - started
        tree.at = time.time()
        return tree

    def _enter(self, d: Dir, path: str, info: os.stat_result, stack: list[_Frame]) -> None:
        self.now = path
        frame = _Frame(d, path, info.st_dev, info.st_blocks > 0)
        try:
            scan = os.scandir(path)
        except OSError:
            d.kind = "denied"
            self._denied(d, path)
        else:
            d.own = bytearray()
            if len(stack) >= DEEP:
                with scan:
                    frame.it = iter(list(scan))
            else:
                frame.scan = frame.it = scan
        stack.append(frame)

    def _denied(self, d: Dir, path: str) -> None:
        d.unread += 1
        assert self.tree is not None
        self.tree.stats.denied(path)

    def _walk(self, frame: _Frame, stack: list[_Frame]) -> bool:
        """Reads on in a folder; True when it entered a folder in it, False at its end."""
        assert self.tree is not None
        d, path, records, types = frame.dir, frame.path, frame.records, frame.types
        add = self.tree.stats.file
        files = size_sum = alloc_sum = 0
        newest = d.newest
        entered = False
        try:
            for entry in frame.it:
                self.count += 1
                if not self.count & 511 and self.late():
                    break
                try:
                    info = entry.stat(follow_symlinks=False)
                except PermissionError:
                    frame.blocked = True
                    continue
                except OSError:
                    continue  # gone meanwhile
                mode = info.st_mode
                if stat.S_ISDIR(mode):
                    child = _folder(entry.name, info)
                    d.add(child)
                    self.kept += 1
                    self.dirs += 1
                    if self.skip is not None and self.skip(entry.name, entry.path):
                        child.kind = "skipped"
                        d.absorb(child, types)
                        continue
                    if info.st_dev != frame.dev:
                        child.kind = "mount"
                        child.alloc = 0
                        if not self.cross or self.mounts.get(entry.path) in PSEUDO:
                            d.absorb(child, types)
                            continue
                    self._enter(child, entry.path, info, stack)
                    entered = True
                    break
                size = info.st_size
                blocks = info.st_blocks
                links = info.st_nlink
                flags = 0
                kind = OTHER
                if stat.S_ISREG(mode):
                    # A file system that does not count blocks (some network and FUSE mounts)
                    # says 0 for every file: there the length is the best there is
                    alloc = blocks * 512 if blocks or frame.blocks else size
                    if size - alloc >= SPARSE_GAP:
                        flags = SPARSE
                    if links > 1:  # each of its names carries its share, like in QDirStat
                        alloc //= links
                        flags |= HARD
                    kind = type_of(entry.name)
                else:
                    alloc = blocks * 512
                    if stat.S_ISLNK(mode):
                        try:
                            os.stat(entry.path)
                        except OSError:
                            flags = BROKEN
                mtime = int(info.st_mtime)
                files += 1
                size_sum += size // links if flags & HARD else size
                alloc_sum += alloc
                if mtime > newest:
                    newest = mtime
                types[kind] += alloc
                add(path, entry.name, size, alloc, mtime, links, flags, mode)
                records.append(
                    (entry.name, size, alloc, mtime, info.st_uid, info.st_gid, mode, links, flags)
                )
                if len(records) >= 4096:
                    self._flush(frame)
        except OSError:
            frame.blocked = True  # the folder could not be read to its end
        d.files += files
        d.size += size_sum
        d.alloc += alloc_sum
        d.newest = newest
        self.files += files
        self.bytes += alloc_sum
        self.lengths += size_sum
        return entered

    def _flush(self, frame: _Frame) -> None:
        d, records = frame.dir, frame.records
        if not records or d.own is None:
            records.clear()
            return
        assert self.tree is not None
        floor = self.tree.floor
        if floor:
            keep = []
            more = d.more
            for r in records:
                if r[1] < floor and r[2] < floor:
                    more = more or [0, 0, 0]
                    more[0] += 1
                    more[1] += r[1]
                    more[2] += r[2]
                else:
                    keep.append(r)
            d.more = more
            records[:] = keep
        d.own += pack(records)
        d.nown += len(records)
        self.kept += len(records)
        records.clear()

    def _finish(self, frame: _Frame, parent: _Frame | None) -> None:
        """A folder is done: its totals go to the folder it is in."""
        assert self.tree is not None
        d = frame.dir
        if frame.scan is not None:
            frame.scan.close()
        self._flush(frame)
        if frame.blocked:
            self._denied(d, frame.path)
        d.close(frame.types)
        if d.own is not None:
            d.own = bytes(d.own)
        if self.tree.floor:
            self.kept -= d.fold(self.tree.floor)
        if parent is not None:
            parent.dir.absorb(d, parent.types)

    def _raise(self, stack: list[_Frame]) -> None:
        """Over the budget: raise the floor until a quarter of the room is free again. A floor
        above everything that was read frees nothing more: then the budget gives way instead."""
        assert self.tree is not None
        busy = {id(f.dir) for f in stack}
        floor = self.tree.floor
        target = self.budget * 3 // 4
        most = max(self.bytes, self.lengths, FLOOR)
        while self.kept > target and floor < MAX_FLOOR and floor <= most:
            floor = max(FLOOR, floor * 2)
            self.kept = self.tree.prune(floor, busy)
        if self.kept > target:
            self.budget = self.kept + self.budget // 4


def _folder(name: str, info: os.stat_result) -> Dir:
    return Dir(
        name,
        "dir",
        info.st_mode,
        info.st_uid,
        info.st_gid,
        int(info.st_mtime),
        info.st_blocks * 512,
    )


# --- a scan file of another machine ---------------------------------------------------------------

_HEADER = re.compile(rb"\[\s*[kq]dirstat\s+(\d+)\.(\d+)\s+cache\s+file\s*\]", re.IGNORECASE)
_UNITS = {b"K": 1 << 10, b"M": 1 << 20, b"G": 1 << 30, b"T": 1 << 40}
_KINDS = {
    b"f": stat.S_IFREG,
    b"l": stat.S_IFLNK,
    b"blockdev": stat.S_IFBLK,
    b"chardev": stat.S_IFCHR,
    b"fifo": stat.S_IFIFO,
    b"socket": stat.S_IFSOCK,
}
MAX_DIRS = 1_500_000
MAX_ENTRIES = 60_000_000
LINE = 16 * 1024  # the format allows 1024 bytes


def _plain(stream: IO[bytes]) -> IO[bytes]:
    """The text of a scan file: unpacked when it is gzip."""
    packed = stream.read(2) == b"\x1f\x8b"
    stream.seek(0)
    return gzip.GzipFile(fileobj=stream) if packed else stream


def _lines(lines: IO[bytes]) -> Iterator[bytes]:
    while raw := lines.readline(LINE + 1):
        if len(raw) > LINE and not raw.endswith(b"\n"):
            raise Unknown("line too long")
        yield raw.strip()


def head(path: str | os.PathLike[str]) -> tuple[str, str]:
    """(the folder that was read, the machine it was read on) from the start of a scan file;
    Unknown when it is none."""
    try:
        with open(path, "rb") as stream:
            source = _lines(_plain(stream))
            if not _HEADER.match(next((x for x in source if x), b"")):
                raise Unknown("no header")
            host = ""
            for n, line in enumerate(source):
                if n > 500:
                    break
                if line[:1] == b"#":
                    note = line[1:].strip()
                    if note[:5].lower() == b"host:":
                        host = note[5:].strip().decode("utf-8", "replace")[:200]
                    continue
                f = line.split()
                if len(f) >= 4 and f[0].lower() == b"d":
                    return "/" + _text(f[1]).strip("/"), host
    except (OSError, EOFError, ValueError) as e:
        raise Unknown(str(e)) from None
    raise Unknown("no folder")


def _number(raw: bytes) -> int:
    unit = _UNITS.get(raw[-1:].upper())
    return int(raw[:-1]) * unit if unit else int(raw)


def _when(raw: bytes) -> int:
    return int(raw, 16) if raw[:2].lower() == b"0x" else int(raw)


def _text(raw: bytes) -> str:
    return unquote_to_bytes(raw).decode("utf-8", "surrogateescape")


class Loader:
    """Builds a tree from a scan file in the QDirStat cache format (1.0 and 2.0, gzip or plain).
    `files`, `dirs` and `bytes` tell how far it is. Lines that cannot be read are skipped."""

    def __init__(
        self, stream: IO[bytes], stop: threading.Event | None = None, budget: int = BUDGET
    ) -> None:
        self.stream = stream
        self.stop = stop or threading.Event()
        self.budget = budget
        self.files = self.dirs = self.bytes = 0
        self.now = ""
        self.host = ""
        self.records = 0  # files that are kept apart
        self.tree: Tree | None = None
        self._here: Dir | None = None
        self._chain: list[tuple[str, Dir]] = []  # the folders from the top down to `_here`
        self._records: list[Record] = []
        self._types = [0] * len(TYPES)
        self._own: dict[int, list[int]] = {}  # per folder: the types of its own files

    def run(self) -> Tree:
        started = time.monotonic()
        try:
            tree = self._read(_plain(self.stream))
        except (OSError, EOFError, struct.error, OverflowError) as e:  # broken or cut off
            raise Unknown(str(e)) from None
        finally:
            self.stream.close()
        tree.seconds = time.monotonic() - started
        tree.at = time.time()
        return tree

    def _read(self, lines: IO[bytes]) -> Tree:
        source = _lines(lines)
        found = _HEADER.match(next((x for x in source if x), b""))
        if not found:
            raise Unknown("no header")
        v2 = int(found.group(1)) >= 2
        n = bad = 0
        for line in source:
            if not line:
                continue
            if line[:1] == b"#":
                self._note(line[1:].strip())
                continue
            n += 1
            if not n & 4095:
                self._check(n)
            try:
                self._line(line.split(), v2)
            except (ValueError, IndexError):
                bad += 1
        self._flush()
        tree = self.tree
        if tree is None or bad > max(100, n // 2):
            raise Unknown("no entries")
        tree.meta = v2
        tree.host = self.host
        order, todo = [], [tree.root]
        while todo:
            d = todo.pop()
            order.append(d)
            if d.children:
                todo.extend(d.children)
        for d in reversed(order):  # folders before the folder they are in
            types = self._own.pop(id(d), None) or [0] * len(TYPES)
            for c in d.children or ():
                d.absorb(c, types)
            d.close(types)
            if d.kind != "denied":
                d.own = bytes(d.own or b"")
        floor, root = tree.floor, tree.root
        while root.held > self.budget and floor <= max(root.alloc, root.size, FLOOR):
            floor = max(FLOOR, floor * 2)
            tree.prune(floor)
        return tree

    def _check(self, n: int) -> None:
        if self.stop.is_set():
            raise Unknown("stopped")
        if n > MAX_ENTRIES:
            raise Unknown("too large")
        tree = self.tree
        if tree is not None and self.records > self.budget * 2:
            # The totals of the folders are only known at the end: until then only files are
            # added up. With every file added up there is nothing left to free
            self._flush()
            floor = tree.floor
            while self.records > self.budget and floor < MAX_FLOOR:
                floor = max(FLOOR, floor * 2)
                self.records = self._drop_files(tree, floor)

    def _note(self, note: bytes) -> None:
        """A comment: QDirStat skips them; our own writer says where the file was made and which
        folders it could not read."""
        tree = self.tree
        word = note[:11].lower()
        if word.startswith(b"host:"):
            self.host = note[5:].strip().decode("utf-8", "replace")[:200]
        elif word == b"unreadable:" and tree is not None:
            path = _text(note[11:].strip())
            tree.stats.denied(path)
            if (d := tree.find(path)) is not None:
                d.unread += 1
                if d.kind == "dir" and not d.nown and not d.children and not self._records:
                    d.kind = "denied"

    def _flush(self) -> None:
        here, tree, records = self._here, self.tree, self._records
        if here is None or tree is None:
            records.clear()
            return
        if records:
            floor = tree.floor
            keep = records
            if floor:
                keep = []
                more = here.more
                for r in records:
                    if r[1] < floor and r[2] < floor:
                        more = more or [0, 0, 0]
                        more[0] += 1
                        more[1] += r[1]
                        more[2] += r[2]
                    else:
                        keep.append(r)
                here.more = more
            if here.own is None:
                here.own = bytearray()
            here.own += pack(keep)
            here.nown += len(keep)
            self.records += len(keep)
            records.clear()
        if any(self._types):
            sums = self._own.setdefault(id(here), [0] * len(TYPES))
            for i, v in enumerate(self._types):
                sums[i] += v
                self._types[i] = 0

    def _line(self, f: list[bytes], v2: bool) -> None:
        kind = f[0].lower()
        path = _text(f[1])
        size = _number(f[2])
        if v2:
            uid, gid, mode, mtime, rest = int(f[3]), int(f[4]), int(f[5], 8), _when(f[6]), f[7:]
        else:
            uid = gid = mode = 0
            mtime, rest = _when(f[3]), f[4:]
        if size < 0 or uid < 0 or gid < 0:
            raise ValueError
        tree = self.tree
        if kind == b"d":
            self._flush()
            path = "/" + path.strip("/")
            if tree is None:
                d = Dir(path, "dir", stat.S_IFDIR | mode, uid, gid, mtime, size)
                tree = self.tree = Tree(path, d, "file")
                self._chain = [(path, d)]
            else:
                if not tree.covers(path) or path == tree.path:
                    self._here = None  # a second tree in the same file: not read
                    return
                parent, _, name = path.rpartition("/")
                parent = parent or "/"
                d = Dir(name, "dir", stat.S_IFDIR | mode, uid, gid, mtime, size)
                chain = self._chain
                while chain and chain[-1][0] != parent:
                    chain.pop()
                if not chain:  # not written in order: find the folder, or make the way to it
                    chain = self._chain = self._way(tree, parent)
                chain[-1][1].add(d)
                chain.append((path, d))
                self.dirs += 1
                if self.dirs > MAX_DIRS:
                    raise Unknown("too large")
            self._here = d
            self.now = path
            return
        if self._here is None or tree is None:
            return
        blocks = links = None
        for i in range(0, len(rest) - 1, 2):
            word = rest[i].lower()
            if word == b"blocks:":
                blocks = int(rest[i + 1])
            elif word == b"links:":
                links = int(rest[i + 1])
        name = path
        if "/" in path:  # with its whole path: it may belong in another folder
            folder, _, name = path.rpartition("/")
            folder = "/" + folder.strip("/")
            if folder != self._chain[-1][0]:
                self._flush()
                target = tree.find(folder)
                if target is None:
                    return
                self._here = target
                self._chain = [(folder, target)]
        here = self._here
        file_kind = _KINDS.get(kind, stat.S_IFREG)
        regular = file_kind == stat.S_IFREG
        flags = 0
        alloc = size if blocks is None else max(0, blocks) * 512
        if regular and size - alloc >= SPARSE_GAP:
            flags = SPARSE
        links = links if links and links > 1 else 1
        if links > 1:
            alloc //= links
            flags |= HARD
        mode |= file_kind
        tree.stats.file(self._chain[-1][0], name, size, alloc, mtime, links, flags, mode)
        self._types[type_of(name) if regular else OTHER] += alloc
        self._records.append((name, size, alloc, mtime, uid, gid, mode, links, flags))
        here.files += 1
        here.size += size // links
        here.alloc += alloc
        if mtime > here.newest:
            here.newest = mtime
        self.files += 1
        self.bytes += alloc
        if len(self._records) >= 4096:
            self._flush()

    def _drop_files(self, tree: Tree, floor: int) -> int:
        """Adds up the files below the floor; returns how many files are still kept apart."""
        tree.floor = floor
        kept, todo = 0, [tree.root]
        while todo:
            d = todo.pop()
            if d.children:
                todo.extend(d.children)
            if d.nown:
                keep = []
                more = d.more
                for r in unpack(d.own):
                    if r[1] < floor and r[2] < floor:
                        more = more or [0, 0, 0]
                        more[0] += 1
                        more[1] += r[1]
                        more[2] += r[2]
                    else:
                        keep.append(r)
                d.more = more
                if len(keep) != d.nown:
                    d.own, d.nown = bytearray(pack(keep)), len(keep)
            kept += d.nown
        return kept

    def _way(self, tree: Tree, path: str) -> list[tuple[str, Dir]]:
        """The folders from the top down to `path`, made where the file did not name them."""
        chain = [(tree.path, tree.root)]
        rest = below(tree.path, path)
        for part in rest.split("/") if rest else ():
            at, here = chain[-1]
            for c in here.children or ():
                if c.name == part:
                    break
            else:
                c = Dir(part)
                here.add(c)
                self.dirs += 1
            chain.append((_join(at, part), c))
        return chain


# --- the disks of this server ---------------------------------------------------------------------


def _unescape(text: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), text)


def mount_table(source: str = "/proc/self/mountinfo") -> list[dict[str, Any]]:
    """What is mounted, as this process sees it: [{path, device, type, read_only}]. The last
    mount on a path wins, like in the kernel. Empty where there is no such table."""
    found: dict[str, dict[str, Any]] = {}
    try:
        with open(source, encoding="utf-8", errors="surrogateescape") as f:
            for line in f:
                left, _, right = line.partition(" - ")
                a, b = left.split(), right.split()
                if len(a) < 6 or len(b) < 2:
                    continue
                path = _unescape(a[4])
                found[path] = {
                    "path": path,
                    "device": _unescape(b[1]),
                    "type": b[0],
                    "read_only": "ro" in a[5].split(","),
                }
    except OSError:
        return []
    return list(found.values())


def fs_of(mounts: dict[str, str], path: str) -> str:
    """The type of the file system a path lies on, from {mount path: type}; "" when unknown."""
    best = ""
    for at in mounts:
        if within(at, path) and len(at) >= len(best):
            best = at
    return mounts.get(best, "")


def disks() -> list[dict[str, Any]]:
    """The real disks that are mounted, with how full they are; folders only, each disk once per
    place it is mounted."""
    out = []
    for m in mount_table():
        if m["type"] in PSEUDO or not os.path.isdir(m["path"]):
            continue
        try:
            usage = os.statvfs(m["path"])
        except OSError:
            continue
        total = usage.f_blocks * usage.f_frsize
        if not total:
            continue
        free = usage.f_bavail * usage.f_frsize
        out.append(
            {
                **m,
                "path": shown(m["path"]),
                "device": shown(m["device"]),
                "total": total,
                "used": total - usage.f_bfree * usage.f_frsize,
                "free": free,
            }
        )
    return sorted(out, key=lambda d: d["path"])


# --- one read at a time, and what was read --------------------------------------------------------

KEEP_S = 3600.0  # a tree nobody looked at for this long is dropped
TREES = 8


class Job:
    """One read that is running, or the last one that ended."""

    def __init__(
        self, space: str, path: str, worker: Reader | Loader, note: dict[str, Any] | None = None
    ) -> None:
        self.space = space  # "disk", or the id of a scan file
        self.path = path
        self.worker = worker
        self.note = note or {}  # what the caller wants back with the state
        self.stop = worker.stop
        self.started = time.monotonic()
        self.done = False
        self.error = ""
        self.thread: threading.Thread | None = None

    def state(self) -> dict[str, Any]:
        w = self.worker
        return {
            **self.note,
            "full": shown(self.path),
            "files": w.files,
            "dirs": w.dirs,
            "bytes": w.bytes,
            "now": shown(w.now),
            "seconds": round(time.monotonic() - self.started, 1),
        }


class Jobs:
    """The reads of this process: one at a time, and the trees that were read."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.job: Job | None = None
        self.trees: list[tuple[str, Tree]] = []

    def running(self) -> Job | None:
        job = self.job
        return job if job is not None and not job.done else None

    def start(
        self, space: str, path: str, worker: Reader | Loader, note: dict[str, Any] | None = None
    ) -> Job:
        """Starts reading in a thread. The same folder twice gives the read that runs; another
        folder while one runs raises Busy."""
        with self.lock:
            job = self.running()
            if job is not None:
                if (job.space, job.path) == (space, path):
                    return job
                raise Busy
            job = self.job = Job(space, path, worker, note)
            job.thread = threading.Thread(
                target=self._run, args=(job,), daemon=True, name="schijfscan"
            )
            job.thread.start()
            return job

    def _run(self, job: Job) -> None:
        try:
            tree = job.worker.run()
        except Unknown as e:
            job.error = "stopped" if str(e) == "stopped" else "unknown"
        except OSError:
            job.error = "gone"
        except Exception:  # a read must never take the process down
            job.error = "failed"
        else:
            self.keep(job.space, tree)
        finally:
            job.worker.tree = None  # the tree lives in `trees` only, so it can be dropped there
            job.done = True

    def keep(self, space: str, tree: Tree) -> None:
        with self.lock:
            self.trees = [(s, t) for s, t in self.trees if (s, t.path) != (space, tree.path)]
            self.trees.append((space, tree))
            self._tidy()

    def _tidy(self) -> None:
        now = time.monotonic()
        self.trees = [(s, t) for s, t in self.trees if now - t.used < KEEP_S]
        self.trees.sort(key=lambda x: x[1].used)
        del self.trees[:-TREES]

    def cover(self, space: str, path: str) -> tuple[Tree, Dir] | None:
        """The newest tree that has this folder, read."""
        with self.lock:
            self._tidy()
            best: tuple[Tree, Dir] | None = None
            for s, tree in self.trees:
                if s != space:
                    continue
                d = tree.find(path)
                if d is None or (d.kind == "mount" and not d.read):
                    continue
                if best is None or tree.at > best[0].at:
                    best = (tree, d)
            return best

    def forget(self, space: str) -> None:
        with self.lock:
            self.trees = [(s, t) for s, t in self.trees if s != space]

    def halt(self) -> None:
        job = self.running()
        if job is not None:
            job.stop.set()


jobs = Jobs()
