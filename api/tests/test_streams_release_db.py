"""A route that streams a file gives its database connection back first.

FastAPI closes the session of a request only after the last byte. The pool has a fixed number of
connections, so a handful of slow downloads kept them all and every other request failed after
30 s. This walks every route: one that gets a session (its own, or through CurrentUser) and
returns a FileResponse or a StreamingResponse has to close or commit that session first."""

import ast
import importlib
import inspect
import pkgutil
import textwrap

from fastapi import APIRouter

from app import db, routers

STREAMS = {"FileResponse", "StreamingResponse", "send_file"}
RELEASES = {"close", "commit"}


def _name(node: ast.AST) -> str:
    func = node.func if isinstance(node, ast.Call) else None
    return getattr(func, "id", getattr(func, "attr", ""))


def _owner(node: ast.AST) -> str:
    return getattr(getattr(getattr(node, "func", None), "value", None), "id", "")


def streams_with_open_session(source: str) -> bool:
    calls = [n for n in ast.walk(ast.parse(textwrap.dedent(source))) if isinstance(n, ast.Call)]
    streams = [n.lineno for n in calls if _name(n) in STREAMS]
    freed = [n.lineno for n in calls if _name(n) in RELEASES and _owner(n) == "session"]
    return any(not any(line < s for line in freed) for s in streams)


def _uses_session(dependant) -> bool:
    return dependant.call is db.get_session or any(map(_uses_session, dependant.dependencies))


def _routes():
    """Every route of every module in app/routers: the plugins attach theirs only when on."""
    for info in pkgutil.iter_modules(routers.__path__, "app.routers."):
        for value in vars(importlib.import_module(info.name)).values():
            if isinstance(value, APIRouter):
                yield from (r for r in value.routes if getattr(r, "dependant", None))


def test_the_check_sees_an_open_session():
    head = "async def x(session):\n"
    assert streams_with_open_session(head + "    return FileResponse('x')\n")
    freed = "    await session.close()\n    return FileResponse('x')\n"
    assert not streams_with_open_session(head + freed)


def test_no_route_streams_with_an_open_session():
    checked, found = set(), set()
    for route in _routes():
        if not _uses_session(route.dependant):
            continue
        name = f"{route.endpoint.__module__}.{route.endpoint.__name__}"
        checked.add(name)
        if streams_with_open_session(inspect.getsource(route.endpoint)):
            found.add(name)
    assert len(checked) > 800  # the walk really saw the routes
    assert found == set()
