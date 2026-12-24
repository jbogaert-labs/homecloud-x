"""Click'n'Load: the button on a website that hands a list of links to a download manager.

Such a website sends the links to a program on your own computer (127.0.0.1, port 9666). The
platform runs elsewhere, so a small user script in the browser (`script`) catches that request
and opens the downloader with it; the person sees the links and starts them. The links are
usually encrypted (AES-128-CBC) with a key that comes along in a piece of JavaScript. That code
is never run: only the plain form, a function that returns the key, is read.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app.downloader import links

MAX_BYTES = 1_000_000
_KEY = re.compile(r"""["']([0-9a-fA-F]{32})["']""")


class Unreadable(ValueError):
    pass


def decrypt(crypted: str, jk: str) -> list[str]:
    """The links of an "addcrypted2" request. Unreadable without a plain key or with other data."""
    keys = set(_KEY.findall(jk))
    if len(keys) != 1:
        raise Unreadable
    key = bytes.fromhex(keys.pop())
    try:
        # In a form a + can arrive as a space
        data = base64.b64decode(crypted.replace(" ", "+"), validate=False)
    except (binascii.Error, ValueError):
        raise Unreadable from None
    if not data or len(data) % 16 or len(data) > MAX_BYTES:
        raise Unreadable
    cipher = Cipher(algorithms.AES(key), modes.CBC(key)).decryptor()
    text = (cipher.update(data) + cipher.finalize()).decode("utf-8", "replace")
    found = links.find(text.replace("\x00", ""))
    if not found:
        raise Unreadable
    return found


def script(base: str) -> str:
    """The user script (for Tampermonkey, Violentmonkey, Greasemonkey) for this platform."""
    text = Path(__file__).with_name("clicknload.user.js").read_text("utf-8")
    return text.replace("__BASE__", json.dumps(base).replace("<", "\\u003c"))
