#!/usr/bin/env python3
"""Reads a folder and writes a scan file for Disk usage in HomeCloud-X (Server tab, "Another
server"). Run it on the machine you want to look at. Nothing is changed or removed there, and only
names and sizes are read, never what is in a file.

    python3 hcx-diskscan.py /folder                  writes hcx-scan-<host>-<date>.cache.gz
    python3 hcx-diskscan.py /folder -o file.gz       another name for the scan file
    python3 hcx-diskscan.py / --cross                also the disks that are mounted below it
    python3 hcx-diskscan.py /folder --exclude .snapshot --exclude "@eaDir"

The file is in the cache format of QDirStat 2.0, so QDirStat opens it too. Needs Python 3.6 or
newer and nothing else.

This file is part of the platform (plugin `schijfgebruik`, docs/schijfgebruik.md) and is handed
out as it is by GET /api/v1/schijfgebruik/server/script: keep it free of imports from the app and
of syntax newer than Python 3.6."""

import argparse
import fnmatch
import gzip
import os
import socket
import stat
import sys
import time
from urllib.parse import quote

VERSION = 1
PSEUDO = frozenset(
    "autofs binfmt_misc bpf cgroup cgroup2 configfs debugfs devfs devpts devtmpfs efivarfs "
    "fusectl hugetlbfs mqueue nsfs proc procfs pstore rpc_pipefs securityfs selinuxfs sysfs "
    "tracefs".split()
)
KINDS = (
    (stat.S_ISREG, "F"),
    (stat.S_ISLNK, "L"),
    (stat.S_ISBLK, "BlockDev"),
    (stat.S_ISCHR, "CharDev"),
    (stat.S_ISFIFO, "FIFO"),
    (stat.S_ISSOCK, "Socket"),
)


def shown(path):
    """A path as the format wants it: with forward slashes, starting with one."""
    if os.sep != "/":
        path = path.replace(os.sep, "/")
    return path if path.startswith("/") else "/" + path


def escaped(text):
    return quote(os.fsencode(text), safe="/:")


def pseudo_mounts():
    """The mount points that are no disk (proc, sysfs, ...), where the system tells."""
    found = set()
    try:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as f:
            for line in f:
                left, _, right = line.partition(" - ")
                a, b = left.split(), right.split()
                if len(a) > 4 and b and b[0] in PSEUDO:
                    found.add(a[4].replace("\\040", " "))
    except OSError:
        pass
    return found


def line_of(kind, name, info):
    """One line: type, name, size, owner, group, permissions, time of change, and the extras."""
    fields = [
        kind,
        name,
        str(info.st_size),
        str(info.st_uid),
        str(info.st_gid),
        f"0{stat.S_IMODE(info.st_mode):03o}",
        f"0x{max(0, int(info.st_mtime)):x}",
    ]
    if kind != "D":
        blocks = getattr(info, "st_blocks", None)
        if kind == "F" and blocks and blocks * 512 < info.st_size:
            fields += ["blocks:", str(blocks)]  # a sparse file: less on disk than its length
        if info.st_nlink > 1:
            fields += ["links:", str(info.st_nlink)]
    return ("\t".join(fields) + "\n").encode("ascii")


def scan(top, out, cross=False, exclude=(), skip_file=None, progress=None):
    """Writes the lines for `top` and everything below it to `out`; returns (files, folders,
    folders that could not be read)."""
    top = os.path.abspath(top)
    start = os.lstat(top)
    if not stat.S_ISDIR(start.st_mode):
        raise NotADirectoryError(top)
    pseudo = pseudo_mounts() if cross else set()
    files = folders = unreadable = 0
    todo = [(top, start, start.st_dev)]
    while todo:
        path, info, device = todo.pop()
        folders += 1
        out.write(line_of("D", escaped(shown(path)), info))
        if info.st_dev != device:
            if not cross or path in pseudo:
                continue  # another disk: named, not read
            device = info.st_dev
        below = []
        try:
            with os.scandir(path) as found:
                for entry in found:
                    try:
                        child = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue  # gone meanwhile
                    if stat.S_ISDIR(child.st_mode):
                        if not any(fnmatch.fnmatch(entry.name, rule) for rule in exclude):
                            below.append((entry.path, child, device))
                        continue
                    if skip_file is not None and os.path.samestat(child, skip_file):
                        continue  # the scan file itself
                    kind = next((k for test, k in KINDS if test(child.st_mode)), "F")
                    out.write(line_of(kind, escaped(entry.name), child))
                    files += 1
                    if progress is not None and not files % 50000:
                        progress(files, folders)
        except OSError:
            unreadable += 1
            out.write(("# Unreadable: " + escaped(shown(path)) + "\n").encode("ascii"))
        below.sort(key=lambda x: x[0], reverse=True)  # the stack gives them back in order
        todo.extend(below)
    return files, folders, unreadable


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Reads a folder and writes a scan file for Disk usage in HomeCloud-X. "
        "Nothing is changed; only names and sizes are read."
    )
    parser.add_argument("folder", help="the folder to read, for example / or /mnt/tank")
    parser.add_argument("-o", "--output", help="the scan file to write (ends in .gz)")
    parser.add_argument(
        "--cross", action="store_true", help="also read the disks that are mounted below it"
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="NAME",
        help="skip folders with this name (* and ? work); may be given more than once",
    )
    args = parser.parse_args(argv)
    host = socket.gethostname() or "server"
    name = args.output or f"hcx-scan-{host}-{time.strftime('%Y%m%d-%H%M')}.cache.gz"
    started = time.time()

    def progress(files, folders):
        print(f"  {files:,} files, {folders:,} folders", file=sys.stderr)

    try:
        with gzip.open(name, "wb", 6) as out:
            head = (
                "[qdirstat 2.0 cache file]\n"
                f"# Generated by hcx-diskscan {VERSION} (HomeCloud-X)\n"
                f"# Host: {host}\n"
                f"# Date: {time.strftime('%Y-%m-%dT%H:%M:%S%z')}\n"
                "# Do not edit!\n"
                "#\n"
                "# Type\tpath\tsize\tuid\tgid\tperm.\tmtime\t<optional fields>\n\n"
            )
            out.write(head.encode("utf-8", "replace"))
            files, folders, unreadable = scan(
                args.folder, out, args.cross, args.exclude, os.stat(name), progress
            )
    except OSError as e:
        print(f"hcx-diskscan: {e}", file=sys.stderr)
        return 1
    seconds = time.time() - started
    print(f"{files:,} files and {folders:,} folders in {seconds:.0f} s.", file=sys.stderr)
    if unreadable:
        print(
            f"{unreadable:,} folders could not be read (run as root to include them).",
            file=sys.stderr,
        )
    print("Upload this file in HomeCloud-X: Disk usage > Server > Another server", file=sys.stderr)
    print(os.path.abspath(name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
