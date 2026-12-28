"""Versleuteld delen met een apparaat dat je niet vertrouwt (docs/synchroniseren.md), zoals
"Untrusted devices" van Syncthing: het andere apparaat bewaart alleen versleutelde namen, inhoud en
gegevens, en geeft die versleuteld terug. Het wachtwoord geldt per map en per apparaat.

- Mapsleutel: scrypt(wachtwoord, "syncthing" + map-ID). Bestandssleutel: HKDF van de mapsleutel
  met de naam.
- Namen en bloksommen: AES-SIV (dezelfde invoer geeft dezelfde uitvoer: het andere apparaat ziet
  zo welke blokken gelijk bleven). Inhoud en gegevens: XChaCha20-Poly1305 met een willekeurig
  nummer.
- Elk blok wordt OVERHEAD bytes groter, en minstens MIN_SIZE bytes voor de versleuteling.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import struct
from functools import lru_cache

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms
from cryptography.hazmat.primitives.ciphers.aead import AESSIV, ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.sync import proto

NONCE = 24
OVERHEAD = NONCE + 16
MIN_SIZE = 1024
DIR_EXT = ".syncthing-enc"
MAX_PART = 200
MAX_REQUEST = proto.MAX_BLOCK + OVERHEAD


class CryptError(ValueError):
    pass


def _known(folder_id: str) -> bytes:
    return b"syncthing" + folder_id.encode()


@lru_cache(maxsize=256)
def folder_key(folder_id: str, password: str) -> bytes:
    """Traag met opzet (scrypt, ±0,1 s en 32 MB): in een thread aanroepen."""
    return hashlib.scrypt(
        password.encode(), salt=_known(folder_id), n=32768, r=8, p=1, dklen=32,
        maxmem=64 * 1024 * 1024,
    )  # fmt: skip


@lru_cache(maxsize=5000)
def file_key(name: str, key: bytes) -> bytes:
    material = key + name.encode("utf-8", "surrogateescape")
    return HKDF(hashes.SHA256(), 32, b"syncthing", None).derive(material)


def seal_fixed(data: bytes, key: bytes, extra: bytes | None = None) -> bytes:
    """AES-SIV zonder nummer: dezelfde invoer geeft dezelfde uitvoer."""
    return AESSIV(key).encrypt(data, [b""] if extra is None else [extra, b""])


def open_fixed(data: bytes, key: bytes, extra: bytes | None = None) -> bytes:
    try:
        return AESSIV(key).decrypt(data, [b""] if extra is None else [extra, b""])
    except (InvalidTag, ValueError) as e:
        raise CryptError("niet te ontsleutelen") from e


def _xchacha(key: bytes, nonce: bytes) -> tuple[ChaCha20Poly1305, bytes]:
    """XChaCha20-Poly1305: een eigen sleutel uit de eerste 16 bytes van het nummer (HChaCha20),
    dan gewoon ChaCha20-Poly1305 met de rest. HChaCha20 is een blok ChaCha20 zonder de laatste
    optelling: die gaat er hier weer af."""
    block = Cipher(algorithms.ChaCha20(key, nonce[:16]), None).encryptor().update(bytes(64))
    words = struct.unpack("<16I", block)
    start = (*struct.unpack("<4I", b"expand 32-byte k"), *struct.unpack("<4I", nonce[:16]))
    out = [(w - s) & 0xFFFFFFFF for w, s in zip(words[:4] + words[12:], start, strict=True)]
    return ChaCha20Poly1305(struct.pack("<8I", *out)), bytes(4) + nonce[16:]


def seal(data: bytes, key: bytes) -> bytes:
    nonce = os.urandom(NONCE)
    box, short = _xchacha(key, nonce)
    return nonce + box.encrypt(short, data, None)


def unseal(data: bytes, key: bytes) -> bytes:
    if len(data) < OVERHEAD:
        raise CryptError("te kort")
    box, short = _xchacha(key, data[:NONCE])
    try:
        return box.decrypt(short, data[NONCE:], None)
    except InvalidTag as e:
        raise CryptError("niet te ontsleutelen") from e


def token(folder_id: str, key: bytes) -> bytes:
    """Waaraan beide kanten zien dat ze hetzelfde wachtwoord gebruiken."""
    return seal_fixed(_known(folder_id), key)


# -- namen ------------------------------------------------------------------------------------


def seal_name(name: str, key: bytes) -> str:
    """Base32 van de versleutelde naam, als pad: A.syncthing-enc/BC/DEFGH…"""
    raw = seal_fixed(name.encode("utf-8", "surrogateescape"), key)
    text = base64.b32hexencode(raw).decode().rstrip("=")
    rest = text[3:]
    parts = [rest[i : i + MAX_PART] for i in range(0, len(rest), MAX_PART)]
    return "/".join([text[0] + DIR_EXT, text[1:3], *parts])


def open_name(name: str, key: bytes) -> str:
    if not name[1:].startswith(DIR_EXT):
        raise CryptError("geen versleutelde naam")
    text = (name[0] + name[1 + len(DIR_EXT) :]).replace("/", "")
    try:
        raw = base64.b32hexdecode(text + "=" * (-len(text) % 8))
    except (binascii.Error, ValueError) as e:
        raise CryptError("geen versleutelde naam") from e
    return open_fixed(raw, key).decode("utf-8", "surrogateescape")


# -- de index ---------------------------------------------------------------------------------


def _place(offset: int) -> bytes:
    return struct.pack(">Q", offset)


def seal_info(fi: proto.FileInfo, key: bytes) -> proto.FileInfo:
    """Wat het andere apparaat van een bestand ziet: een versleutelde naam, blokken die elk iets
    groter zijn, en de echte gegevens versleuteld in `encrypted`."""
    own = file_key(fi.name, key)
    is_file = fi.type == proto.FILE
    out = proto.FileInfo(
        name=seal_name(fi.name, key),
        type=proto.FILE if is_file else proto.DIRECTORY,
        modified_s=1234567890,
        deleted=fi.deleted,
        invalid=fi.invalid,
        no_permissions=False,
        # Oplopend bij elke wijziging en overal gelijk: het andere apparaat kan geen conflicten
        # oplossen en bewaart gewoon de hoogste
        version={1: sum(fi.version.values()) % proto.U64},
        sequence=fi.sequence,
        encrypted=seal(fi.encode(), own),
    )
    if is_file:
        offset = 0
        for b in fi.blocks:
            size = max(b.size, MIN_SIZE) + OVERHEAD
            out.blocks.append(proto.Block(offset, size, seal_fixed(b.hash, own, _place(b.offset))))
            offset += size
        out.size = offset
        out.block_size = (fi.block_size or proto.MIN_BLOCK) + OVERHEAD
    return out


def open_info(fi: proto.FileInfo, key: bytes) -> proto.FileInfo:
    name = open_name(fi.name, key)
    try:
        real = proto.FileInfo.decode(unseal(fi.encrypted, file_key(name, key)))
    except proto.ProtoError as e:
        raise CryptError("onleesbare gegevens") from e
    if real.name != name:
        raise CryptError("de naam klopt niet")
    real.sequence = fi.sequence  # die telt het andere apparaat zelf
    return real


# -- blokken ----------------------------------------------------------------------------------


def seal_request(req: proto.Request, key: bytes) -> proto.Request:
    """The hash goes along sealed, like the one in the index (Syncthing since 1.28.1): from 2.1
    on the other device refuses a request without one."""
    digest = b""
    if req.hash:
        digest = seal_fixed(req.hash, file_key(req.name, key), _place(req.offset))
    return proto.Request(
        req.id, req.folder, seal_name(req.name, key), req.offset + req.block_no * OVERHEAD,
        max(req.size, MIN_SIZE) + OVERHEAD, digest, block_no=req.block_no,
    )  # fmt: skip


def open_request(req: proto.Request, key: bytes) -> proto.Request:
    if not MIN_SIZE + OVERHEAD <= req.size <= MAX_REQUEST or req.block_no < 0:
        raise CryptError("ongeldig verzoek")
    name = open_name(req.name, key)
    offset = req.offset - req.block_no * OVERHEAD
    digest = b""
    if req.hash:
        own = file_key(name, key)
        if offset < 0:
            raise CryptError("ongeldig verzoek")
        try:
            digest = open_fixed(req.hash, own, _place(offset))
        except CryptError:
            digest = open_fixed(req.hash, own)  # oudere versies: zonder de plek
    return proto.Request(
        req.id, req.folder, name, offset, req.size - OVERHEAD, digest, block_no=req.block_no
    )


def seal_block(data: bytes, name: str, key: bytes) -> bytes:
    if len(data) < MIN_SIZE:
        data += os.urandom(MIN_SIZE - len(data))
    return seal(data, file_key(name, key))


def open_block(data: bytes, name: str, key: bytes, size: int) -> bytes:
    return unseal(data, file_key(name, key))[:size]
