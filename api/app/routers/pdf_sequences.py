"""Saved sequences of PDF operations (docs/tools.md): "compress, then page numbers", with their
settings, under a name. Running one is POST /api/v1/tools/pdf/sequence (pdf_tools.py), per PDF.

GET /api/v1/tools/pdf-sequences            -> {items: [{name, steps: [{tool, op, opts}]}]}
PUT /api/v1/tools/pdf-sequences {items}    -> the same; the whole list of this user

Stored in the setting `pdf_sequences:<user>`, no migration. tool is the name of the step in the web
app (page numbers and watermark are both op "stamp"). A step with a password is refused.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app import errors
from app.db import Session
from app.models import Setting
from app.routers.pdf_tools import MAX_STEPS, valid_steps
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/tools/pdf-sequences", tags=["tools"], include_in_schema=False)

MAX_ITEMS = 50
# The options of one sequence: the same limit as the route that runs it
MAX_OPTS = 10_000


class Step(BaseModel):
    tool: str = Field(pattern=r"^[a-z_]{1,40}$")
    op: str = Field(max_length=40)
    opts: dict[str, Any]


class Sequence(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    steps: list[Step] = Field(min_length=1, max_length=MAX_STEPS)


class Sequences(BaseModel):
    items: list[Sequence] = Field(max_length=MAX_ITEMS)


def _key(user) -> str:
    return f"pdf_sequences:{user.id}"


@router.get("")
async def get_sequences(user: CurrentUser, session: Session) -> Sequences:
    row = await session.get(Setting, _key(user))
    return Sequences.model_validate(row.value if row is not None else {"items": []})


@router.put("")
async def put_sequences(body: Sequences, user: CurrentUser, session: Session) -> Sequences:
    for item in body.items:
        steps = [s.model_dump() for s in item.steps]
        if not valid_steps(steps) or len(json.dumps(steps)) > MAX_OPTS:
            raise errors.fail(422, "invalid_input", "Ongeldige invoer")
    value = body.model_dump()
    row = await session.get(Setting, _key(user))
    if row is None:
        session.add(Setting(key=_key(user), value=value))
    else:
        row.value = value
    await session.commit()
    return body
