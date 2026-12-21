"""Geheimen versleuteld in de database: AES-GCM (256 bit) met een sleutel per doel, afgeleid van
het app-geheim (HKDF-SHA256, info "platform <doel> v1"). De naam van het geheim is associated
data, zodat een waarde niet naar een andere naam te kopiëren is.

Dat beschermt tegen een gelekte kopie van de database (een backup, een dump) zonder het
app-geheim; tegen iemand met de hele data-map en de omgeving niet.
"""

from __future__ import annotations

import base64
import binascii
import os
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import Settings, get_settings

VERSION = 1


def _aead(settings: Settings, purpose: str) -> AESGCM:
    key = HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=f"platform {purpose} v1".encode()
    ).derive(settings.secret().encode())
    return AESGCM(key)


def seal(purpose: str, name: str, value: bytes, settings: Settings | None = None) -> dict[str, Any]:
    """value versleuteld, met een nieuwe nonce: {"v", "nonce", "ct"} (JSON-baar)."""
    nonce = os.urandom(12)
    ct = _aead(settings or get_settings(), purpose).encrypt(nonce, value, name.encode())
    return {
        "v": VERSION,
        "nonce": base64.b64encode(nonce).decode(),
        "ct": base64.b64encode(ct).decode(),
    }


def unseal(purpose: str, name: str, entry: Any, settings: Settings | None = None) -> bytes | None:
    """De waarde, of None (geen, een andere versie, of niet te ontsleutelen: een ander app-geheim,
    een ander doel of een andere naam)."""
    if not isinstance(entry, dict) or entry.get("v") != VERSION:
        return None
    try:
        nonce = base64.b64decode(str(entry["nonce"]), validate=True)
        ct = base64.b64decode(str(entry["ct"]), validate=True)
        return _aead(settings or get_settings(), purpose).decrypt(nonce, ct, name.encode())
    except (KeyError, ValueError, binascii.Error, InvalidTag):
        return None


def seal_text(purpose: str, name: str, value: bytes, settings: Settings | None = None) -> str:
    """Compact: base64url (zonder =) van nonce + versleuteld, voor een kolom met een vaste lengte.
    20 bytes worden 64 tekens."""
    nonce = os.urandom(12)
    ct = _aead(settings or get_settings(), purpose).encrypt(nonce, value, name.encode())
    return base64.urlsafe_b64encode(nonce + ct).decode().rstrip("=")


def unseal_text(
    purpose: str, name: str, text: str, settings: Settings | None = None
) -> bytes | None:
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
        return _aead(settings or get_settings(), purpose).decrypt(raw[:12], raw[12:], name.encode())
    except (ValueError, binascii.Error, InvalidTag):
        return None
