"""Saved sequences of PDF operations, and running one (op "sequence")."""

from __future__ import annotations

import io
import json
import zipfile

import pypdfium2 as pdfium
import pytest

from tests.test_files import new_user, put, root
from tests.tools.test_pdf_work import make_pdf

pytestmark = pytest.mark.anyio

SAVED = "/api/v1/tools/pdf-sequences"
RUN = "/api/v1/tools/pdf/sequence"


def step(op: str, **opts) -> dict:
    return {"op": op, "opts": opts}


async def test_saved_per_user(client, admin):
    jonas, _ = admin
    bob = await new_user(client, jonas, "bob@example.org")
    assert (await client.get(SAVED, headers=bob)).json() == {"items": []}
    items = [{"name": "Scans", "steps": [{"tool": "compress"} | step("compress", dpi=120)]}]
    r = await client.put(SAVED, json={"items": items}, headers=bob)
    assert r.status_code == 200, r.text
    assert (await client.get(SAVED, headers=bob)).json() == {"items": items}
    assert (await client.get(SAVED, headers=jonas)).json() == {"items": []}
    for bad in (
        [],
        [step("merge")],
        [step("unlock", password="x")],
        [step("rotate", password="x")],
        [step("nothing")],
        [step("text"), step("rotate")],
        [step("rotate")] * 11,
        [step("redact", find=["x" * 11_000])],
    ):
        steps = [{"tool": "x"} | s for s in bad]
        body = {"items": [{"name": "x", "steps": steps}]}
        assert (await client.put(SAVED, json=body, headers=bob)).status_code == 422, bad
    assert (await client.get(SAVED, headers=bob)).json() == {"items": items}


async def test_runs_the_steps(client, admin, tmp_path):
    jonas, _ = admin
    data = make_pdf(tmp_path / "a.pdf", 5).read_bytes()
    up = [("files", ("rapport.pdf", data, "application/pdf"))]

    async def run(*steps, **kw):
        form = {"opts": json.dumps({"steps": list(steps)})} | kw.pop("form", {})
        return await client.post(RUN, data=form, headers=jonas, **kw)

    r = await run(step("remove", spec="1"), step("rotate", angle=90), files=up)
    assert r.status_code == 200, r.text
    assert "bewerkt" in r.headers["content-disposition"]
    doc = pdfium.PdfDocument(r.content)
    assert len(doc) == 4 and doc[0].get_rotation() == 90

    # A split gives several files, and the next step goes over each of them
    r = await run(step("split", mode="every", n=2), step("rotate", angle=90), files=up)
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        docs = [pdfium.PdfDocument(z.read(n)) for n in z.namelist()]
        assert len(set(z.namelist())) == 3
    assert [len(d) for d in docs] == [2, 2, 1] and all(d[0].get_rotation() == 90 for d in docs)

    # Next to the original in Files, ending in text
    home = (await root(client, jonas))["folder"]["id"]
    node = (await put(client, jonas, home, "rapport.pdf", data)).json()
    r = await run(step("pages", spec="2"), step("text"), form={"ids": node["id"], "save": "true"})
    assert r.status_code == 201, r.text
    assert [n["name"] for n in r.json()["nodes"]] == ["rapport (bewerkt).txt"]

    for steps in ([], [step("text"), step("rotate")], [step("merge")], [{"op": "rotate"}]):
        r = await run(*steps, files=up)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "invalid_input"
    r = await run(step("pages", spec="9"), step("rotate"), files=up)
    assert r.json()["detail"]["code"] == "pdf_pages"


async def test_protected_pdf(client, admin, tmp_path):
    jonas, _ = admin
    data = make_pdf(tmp_path / "a.pdf", 2).read_bytes()
    up = [("files", ("a.pdf", data, "application/pdf"))]
    r = await client.post(
        "/api/v1/tools/pdf/protect",
        data={"opts": json.dumps({"user_password": "geheim", "owner_password": "baas"})},
        files=up,
        headers=jonas,
    )
    locked = [("files", ("a.pdf", r.content, "application/pdf"))]
    steps = {"steps": [step("remove", spec="1"), step("rotate", angle=90)]}
    r = await client.post(RUN, data={"opts": json.dumps(steps)}, files=locked, headers=jonas)
    assert r.json()["detail"]["code"] == "pdf_password"
    opts = json.dumps(steps | {"password": "geheim"})
    r = await client.post(RUN, data={"opts": opts}, files=locked, headers=jonas)
    assert r.status_code == 200, r.text
    assert len(pdfium.PdfDocument(r.content)) == 1
