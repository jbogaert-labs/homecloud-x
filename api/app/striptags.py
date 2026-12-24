"""Remove HTML tags from a text.

The result is that of `re.sub(r"<[^>]+>", "", text)`, in time proportional to the length: past the
last ">" there cannot be a tag anymore, so that part is kept as it is."""

from __future__ import annotations


def strip_tags(text: str, by: str = "") -> str:
    out: list[str] = []
    kept = 0  # everything before this is in `out`
    start = text.find("<")
    while start >= 0:
        end = text.find(">", start + 1)
        if end < 0:
            break
        if end == start + 1:  # "<>" is not a tag
            start = text.find("<", end)
            continue
        out += (text[kept:start], by)
        kept = end + 1
        start = text.find("<", kept)
    out.append(text[kept:])
    return "".join(out)
