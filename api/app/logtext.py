"""Values from a request in a log line: line breaks escaped, so one entry stays one line."""


def clean(value: object) -> str:
    """The value as text without raw line breaks, safe to put in a log message."""
    return str(value).replace("\r", "\\r").replace("\n", "\\n")
