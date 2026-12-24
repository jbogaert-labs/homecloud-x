from app import logtext


def test_clean_escapes_line_breaks():
    assert logtext.clean("a\nb\r\nc") == "a\\nb\\r\\nc"


def test_clean_keeps_other_values():
    assert logtext.clean(42) == "42"
    assert logtext.clean("plain text") == "plain text"
