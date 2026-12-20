"""docs/tools.md has a table of contents at the top that follows the ## headings exactly: a new
heading without a line in the contents, or a link to a heading that no longer exists, fails this
test. Regenerate: `python -m tests.test_docs_tools_toc` (from api/)."""

from __future__ import annotations

import re
from pathlib import Path

DOC = Path(__file__).resolve().parents[2] / "docs" / "tools.md"
START = "## Contents"


def slug(heading: str) -> str:
    """Het anker dat GitHub voor een kop maakt: klein, leestekens weg, spaties worden '-'."""
    s = heading.strip().lower()
    s = re.sub(r"[^\w\- ]", "", s)
    return s.replace(" ", "-")


def headings(text: str) -> list[str]:
    return [h for h in re.findall(r"^## (.+)$", text, re.M) if h != START[3:]]


def toc(text: str) -> str:
    lines = [f"- [{h}](#{slug(h)})" for h in headings(text)]
    return START + "\n\n" + "\n".join(lines) + "\n"


def current(text: str) -> str:
    i = text.index(START)
    j = text.index("\n## ", i + 1)
    return text[i : j + 1].rstrip("\n") + "\n"


def test_slug_zoals_github():
    assert slug("Deel 1: hulpjes in de browser") == "deel-1-hulpjes-in-de-browser"
    assert slug("Groottegrens vóór het uploaden (backlog-tools punt 41)") == (
        "groottegrens-vóór-het-uploaden-backlog-tools-punt-41"
    )
    assert slug("TOML en tekst-hulpjes (backlog-tools punten 37 en 38)") == (
        "toml-en-tekst-hulpjes-backlog-tools-punten-37-en-38"
    )


def test_inhoud_volgt_de_koppen():
    text = DOC.read_text(encoding="utf-8")
    assert START in text, "docs/tools.md has no contents"
    assert current(text) == toc(text), "the contents of docs/tools.md are out of date: regenerate them"


def test_elk_anker_bestaat_en_is_uniek():
    text = DOC.read_text(encoding="utf-8")
    slugs = [slug(h) for h in headings(text)]
    assert len(slugs) == len(set(slugs)), "two headings with the same anchor"


if __name__ == "__main__":
    text = DOC.read_text(encoding="utf-8")
    if START in text:
        text = text.replace(current(text), toc(text), 1)
    else:
        first = text.index("\n## ") + 1
        text = text[:first] + toc(text) + "\n" + text[first:]
    DOC.write_text(text, encoding="utf-8")
