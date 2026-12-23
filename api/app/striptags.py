"""Remove HTML tags from a text.

Past the last ">" there cannot be a tag anymore: that part is kept as it is. The result is that of
`re.sub(r"<[^>]+>", "", text)`, in time proportional to the length."""

from __future__ import annotations

import re

_TAG = re.compile(r"<[^>]+>")


def strip_tags(text: str, by: str = "") -> str:
    end = text.rfind(">") + 1
    return _TAG.sub(by, text[:end]) + text[end:]
