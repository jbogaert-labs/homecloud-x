"""The site manager of FileZilla (sitemanager.xml, or File → Export) as connections of External
storage. Passwords are only base64 in that file, unless FileZilla has a master password: those
cannot be read, and the connection comes without one."""

from __future__ import annotations

import base64
import binascii
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from app.extern.base import ExternError, clean

MAX_BYTES = 5 * 1024 * 1024
MAX_SITES = 1000
HOST = re.compile(r"^[A-Za-z0-9.:\-\[\]_]{1,253}$")
# ServerProtocol of FileZilla. 0 is "explicit FTP over TLS if available": that becomes FTPS, which
# never falls back to a password in plain text. 3 is FTPS on its own port (implicit): not supported
KINDS = {0: "ftps", 1: "sftp", 4: "ftps", 6: "ftp"}
PORTS = {"ftps": 21, "sftp": 22, "ftp": 21}


@dataclass
class Site:
    name: str
    data: dict[str, Any] = field(default_factory=dict)
    problem: str = ""  # protocol, invalid


def remote_dir(text: str) -> str:
    """FileZilla writes a path as "1 0 4 home 3 web": type, prefix, then length and name."""
    m = re.match(r"^\d+ (\d+)(?: |$)", text)
    if not m:
        return "/"
    pos = m.end()
    if int(m.group(1)):  # a prefix (a drive, VMS): not a path for us
        return "/"
    parts = []
    while pos < len(text):
        m = re.compile(r"(\d+) ").match(text, pos)
        if not m:
            return "/"
        end = m.end() + int(m.group(1))
        parts.append(text[m.end() : end])
        pos = end + 1
    try:
        return clean("/" + "/".join(parts))
    except ExternError:
        return "/"


def _walk(node: ET.Element, folder: str, depth: int = 0) -> Iterator[tuple[str, ET.Element]]:
    for child in node:
        if child.tag == "Server":
            yield folder, child
        elif child.tag == "Folder" and depth < 20:
            name = (child.text or "").strip()
            yield from _walk(child, f"{folder}{name} / " if name else folder, depth + 1)


def _number(server: ET.Element, tag: str, default: int = 0) -> int:
    text = (server.findtext(tag) or "").strip()
    return int(text) if text.isdecimal() and len(text) < 8 else default


def _password(server: ET.Element) -> str:
    node = server.find("Pass")
    if node is None or not node.text:
        return ""
    how = node.get("encoding")
    if how == "base64":
        try:
            return base64.b64decode(node.text, validate=True).decode()
        except (binascii.Error, UnicodeDecodeError):
            return ""
    return "" if how else node.text


def read(data: bytes) -> list[Site]:
    """ValueError: this is not a file of FileZilla."""
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError("doctype")
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, LookupError) as e:
        raise ValueError("xml") from e
    servers = root if root.tag == "Servers" else root.find("Servers")
    if not root.tag.startswith("FileZilla") or servers is None:
        raise ValueError("no sites")
    out = []
    for folder, server in _walk(servers, ""):
        if len(out) >= MAX_SITES:
            break
        host = (server.findtext("Host") or "").strip()
        own = (server.findtext("Name") or (server.text or "")).strip() or host or "?"
        name = (folder + own)[:100]
        kind = KINDS.get(_number(server, "Protocol", -1))
        if kind is None:
            out.append(Site(name, problem="protocol"))
            continue
        port = _number(server, "Port") or PORTS[kind]
        username = (server.findtext("User") or "").strip()
        if not HOST.match(host) or port > 65535 or len(username) > 254:
            out.append(Site(name, problem="invalid"))
            continue
        out.append(
            Site(
                name,
                {
                    "name": name,
                    "kind": kind,
                    "host": host,
                    "port": port,
                    "path": remote_dir(server.findtext("RemoteDir") or "")[:2000],
                    "username": username,
                    "password": _password(server)[:1000],
                },
            )
        )
    return out
