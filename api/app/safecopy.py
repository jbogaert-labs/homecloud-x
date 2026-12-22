"""Second names (hard links) and verified copies for files whose first name is deleted afterwards.

An import that moves a file, or a download that is staged for one, gives the content a new name
and then removes the old name. On an ordinary file system a hard link does that without using
extra space. On a SeaweedFS mount it is not relied on: files taken in that way were later found
without content. The cause is not established, so on SeaweedFS nothing is ever hard linked. The
content is copied, flushed, read back from the storage and compared by SHA-256, and only when that
matches does the copy get its final name. Callers delete the source after that, never before.

`links_safe` decides from /proc/self/mountinfo. A mount that cannot be identified counts as unsafe:
a copy costs space and time, a wrong link can cost the content.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import os
import re
import shutil
from pathlib import Path

CHUNK = 1024 * 1024
MOUNTINFO = Path("/proc/self/mountinfo")
# A hard link is not possible here (another file system, no permission, no support): copy
NO_LINK = frozenset({errno.EXDEV, errno.EPERM, errno.ENOTSUP, errno.EMLINK})
_OCTAL = re.compile(r"\\([0-7]{3})")


class CopyMismatch(OSError):
    """The copy does not read back as the content of the source; the source must stay."""

    def __init__(self, name: str):
        super().__init__(errno.EIO, f"the copy of {name} does not match its source")


def _unescape(field: str) -> str:
    """mountinfo writes a space, tab, newline and backslash in a path as \\ooo."""
    return _OCTAL.sub(lambda m: chr(int(m[1], 8)), field)


def _mount_of(path: Path) -> tuple[str, str] | None:
    """(file system type, source) of the mount that holds this path; None if unknown."""
    try:
        real = Path(os.path.realpath(path))
        lines = MOUNTINFO.read_text(encoding="utf-8", errors="surrogateescape").splitlines()
    except OSError:
        return None
    best: tuple[int, str, str] | None = None
    for line in lines:
        left, sep, right = line.partition(" - ")
        fields, tail = left.split(" "), right.split(" ")
        if not sep or len(fields) < 5 or len(tail) < 2:
            continue
        point = Path(_unescape(fields[4]))
        depth = len(point.parts)
        # The deepest mount point wins; of two on the same point, the last one is on top
        if real.is_relative_to(point) and (best is None or depth >= best[0]):
            best = (depth, tail[0], _unescape(tail[1]))
    return best[1:] if best is not None else None


def links_safe(path: Path) -> bool:
    """Whether a hard link next to this path keeps its content once the other name is gone.
    False on a SeaweedFS mount, and when the mount cannot be identified."""
    mount = _mount_of(path)
    return mount is not None and not any("seaweed" in field.lower() for field in mount)


def sha_on_disk(path: Path) -> str:
    """The SHA-256 of a file as the storage returns it: the page cache is dropped first."""
    digest = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
    try:
        with contextlib.suppress(OSError, AttributeError):
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        while chunk := os.read(fd, CHUNK):
            digest.update(chunk)
    finally:
        os.close(fd)
    return digest.hexdigest()


def copy_verified(src: Path, dest: Path, sha: str | None = None) -> None:
    """Copies src to dest and proves the copy before it gets its name. dest is either absent or
    complete, also after a crash halfway. With sha, the source must have that content too.
    CopyMismatch or another OSError: nothing changed at dest."""
    # A fixed name per destination, so a retry overwrites what a crash left behind
    mark = hashlib.sha256(os.fsencode(dest.name)).hexdigest()[:16]
    part = dest.with_name(f".copy-{mark}.part")
    digest = hashlib.sha256()
    try:
        with open(src, "rb") as reader, open(part, "wb") as writer:
            while chunk := reader.read(CHUNK):
                digest.update(chunk)
                writer.write(chunk)
            writer.flush()
            os.fsync(writer.fileno())
        copied = digest.hexdigest()
        if sha not in (None, copied) or sha_on_disk(part) != copied:
            raise CopyMismatch(src.name)
        shutil.copystat(src, part)
        os.replace(part, dest)
    except BaseException:
        with contextlib.suppress(OSError):
            part.unlink(missing_ok=True)
        raise


def link_or_copy(src: Path, dest: Path) -> None:
    """A second name for src where that is safe, otherwise a verified copy."""
    if links_safe(dest.parent):
        try:
            os.link(src, dest)
            return
        except OSError as exc:
            if exc.errno not in NO_LINK:
                raise
    copy_verified(src, dest)


def same_content(a: Path, b: Path) -> bool:
    """Whether both names hold the same content (one file with two names counts)."""
    if os.path.samefile(a, b):
        return True
    return a.stat().st_size == b.stat().st_size and sha_on_disk(a) == sha_on_disk(b)
