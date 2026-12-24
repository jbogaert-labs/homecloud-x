"""If-None-Match."""


def matches(header: str | None, etag: str) -> bool:
    """Compares weakly, as RFC 9110 asks for If-None-Match: a proxy that compresses an answer
    turns "x" into W/"x". "*" always matches."""
    wanted = etag.removeprefix("W/")
    tags = (tag.strip() for tag in (header or "").split(","))
    return any(tag == "*" or tag.removeprefix("W/") == wanted for tag in tags)
