"""HTML for the own translation engine: the text between the tags, and the same page with the
translation in its place. Tags, comments, scripts, styles and code stay as they are."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass

# Everything that is not text; the second part takes an element with its content. What is not
# closed runs to the end, so that every character is looked at once.
_KEEP = re.compile(
    r"<!--.*?(?:-->|\Z)|<(script|style|code|pre|textarea)\b[^>]*>.*?(?:</\1\s*>|\Z)"
    r"|<[a-zA-Z/!?][^>]*(?:>|\Z)",
    re.S | re.I,
)


@dataclass(frozen=True)
class Page:
    # A string is copied, None is the place of the next text
    parts: tuple[str | None, ...]
    texts: tuple[str, ...]


def split(source: str) -> Page:
    parts: list[str | None] = []
    texts: list[str] = []

    def text(piece: str) -> None:
        if piece.strip():
            parts.append(None)
            texts.append(html.unescape(piece))
        elif piece:
            parts.append(piece)

    at = 0
    for m in _KEEP.finditer(source):
        text(source[at : m.start()])
        parts.append(m.group(0))
        at = m.end()
    text(source[at:])
    return Page(tuple(parts), tuple(texts))


def join_all(pages: list[Page], done: list[str]) -> list[str]:
    """The pages again, with `done` (the translated texts of all pages, in order)."""
    rest = iter(done)
    return [
        "".join(html.escape(next(rest), quote=False) if p is None else p for p in page.parts)
        for page in pages
    ]
