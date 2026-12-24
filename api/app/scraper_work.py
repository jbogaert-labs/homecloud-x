"""Het rekenwerk van de webscraper: pagina's van het internet lezen met selectors en regexen van
gebruikers. Altijd in een eigen proces met grenzen (app/apart.py), nooit in de API zelf.

`call` en `extract` zijn voor de API; de functies onder "in het proces" krijgen gewone gegevens en
geven gewone gegevens terug (JSON).
"""

from __future__ import annotations

from typing import Any

from app import apart
from app import scraper_extract as sx
from app import websites_text as wt

CPU_S = 10


async def call(name: str, *args: Any) -> Any:
    """Een functie hieronder, in het proces. SpecError zoals de functie hem gaf, of too_slow
    (over de grens) of parse (gecrasht op deze pagina)."""
    try:
        return await apart.call(f"app.scraper_work:{name}", *args, cpu_s=CPU_S)
    except apart.Refused as e:
        raise sx.SpecError(e.code, e.about) from None
    except apart.TooSlow:
        raise sx.SpecError("too_slow") from None
    except apart.Failed:
        raise sx.SpecError("parse") from None


async def extract(text: str, url: str, spec: sx.Spec) -> sx.Extract:
    return sx.Extract(**await call("page", text, url, spec))


# --- in het proces ------------------------------------------------------------------------------


def page(text: str, url: str, spec: sx.Spec) -> dict[str, Any]:
    ex = sx.extract(text, url, spec)
    return {"items": ex.items, "next_url": ex.next_url, "title": ex.title, "found": ex.found}


def detail(text: str, url: str, source: str, fields: list[sx.Field]) -> dict[str, Any]:
    return sx.detail(text, url, source, fields)


def preview(
    text: str, url: str, spec: sx.Spec | None, suggest: bool, source: str, item: str
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    if spec is not None:
        ex = sx.extract(text, url, spec)
        result.update(
            items=ex.items[:20],
            count=len(ex.items),
            found=ex.found,
            next_url=ex.next_url,
            title=ex.title,
        )
    if suggest:
        result["suggestions"] = sx.suggest(text, source, item)
    return result


def xml_page(sel: Any, text: str) -> dict[str, list[str]]:
    from app import scraper_sitemap as sm  # imports this module

    return sm.xml_page(sel, text)


def sitemap_page(sitemap: Any, task: Any, text: str, url: str) -> dict[str, Any]:
    from app import scraper_sitemap as sm  # imports this module

    records, tasks, xml = sm.process(sitemap, task, text, url)
    return {
        "records": records,
        "tasks": [[t.url, t.parent, t.base] for t in tasks],
        "xml": [s.id for s in xml],
    }


def sitemap_preview(sitemap: Any, parent: str, text: str, url: str) -> dict[str, Any]:
    from app import scraper_sitemap as sm  # imports this module

    records, tasks, _xml = sm.process(sitemap, sm.Task(url, parent), text, url)
    here = sm.Page(wt.parse_html(text), url)
    tables: dict[str, list[str]] = {}
    for sel in sitemap.selectors:
        found = here.select(sel.query, here.root) if sel.type == "SelectorTable" else []
        if found:
            tables[sel.id] = sm.table_headers(sel, found[0])
    return {
        "url": url,
        "title": wt.page_title(here.root),
        "records": records[:50],
        "count": len(records),
        "counts": counts(sitemap, here, parent),
        "links": [{"url": t.url, "selector": t.parent} for t in tasks[:100]],
        "tables": tables,
    }


def counts(sitemap: Any, page: Any, parent: str) -> dict[str, int]:
    """Hoeveel elementen elke selector op deze pagina vindt, binnen de elementen van zijn ouder
    (een selector onder een link werkt pas op de pagina erachter: die telt hier niet)."""
    out: dict[str, int] = {}

    def walk(pid: str, els: list[wt.El], depth: int) -> None:
        for sel in sitemap.children(pid):
            if sel.query is None or (sel.id == pid and not sel.is_element):
                continue
            hits = [h for e in els for h in page.select(sel.query, e)]
            out[sel.id] = out.get(sel.id, 0) + len(hits)
            if sel.is_element and depth < 10 and sel.id != pid:
                walk(sel.id, hits[:500] if sel.multiple else hits[:1], depth + 1)
            if sel.is_pagination and sel.id != pid and depth < 10:
                walk(sel.id, [page.root], depth + 1)  # de eerste pagina hoort erbij

    walk(parent, [page.root], 0)
    return out


def instant(
    text: str,
    url: str,
    kind: str,
    item: str,
    wanted: list[dict[str, Any]],
    next_: str,
    pick_: int,
) -> dict[str, Any]:
    """Het werk van /instant (in het proces): herkennen of, met een vaste opzet, gewoon
    uithalen."""
    from app import scraper_instant as si

    fixed = bool(wanted)
    if kind == "json":
        data = sx.parse_json(text)
        if fixed:
            spec = sx.make_spec("json", item, si.fields_of(wanted), next_)
            ex = sx.extract(text, url, spec)
            nxt = {"selector": next_, "url": ex.next_url, "text": ""} if ex.next_url else None
            return {"rows": ex.items, "found": ex.found, "next": nxt, "item": item,
                    "columns": wanted}  # fmt: skip
        tables = si.json_tables(data)
        if not tables and not item:
            return {"error": "no_table"}
        pick = min(pick_, len(tables) - 1) if tables and not item else -1
        path = item or tables[pick]["selector"]
        columns = si.json_columns(data, path)
        if not columns:
            return {"error": "empty" if item else "no_table", "tables": tables, "pick": pick,
                    "item": path}  # fmt: skip
        nxt_path = si.json_next(data)
        spec = sx.make_spec("json", path, si.fields_of(columns), nxt_path)
        ex = sx.extract(text, url, spec)
        nxt = {"selector": nxt_path, "url": ex.next_url, "text": ""} if ex.next_url else None
        return {
            "tables": tables,
            "pick": pick,
            "item": path,
            "columns": [c.public() for c in columns],
            "rows": ex.items,
            "found": ex.found,
            "next": nxt,
            "next_candidates": [nxt] if nxt else [],
        }
    if fixed:
        spec = sx.make_spec("html", item, si.fields_of(wanted), next_)
        ex = sx.extract(text, url, spec)
        nxt = {"selector": next_, "url": ex.next_url, "text": ""} if ex.next_url else None
        return {"title": ex.title, "rows": ex.items, "found": ex.found, "next": nxt,
                "item": item, "columns": wanted}  # fmt: skip
    root = wt.parse_html(text)
    page = si.Page(root)
    title = wt.page_title(root)
    found = si.find_tables(page, url)
    candidates = si.find_next(page, url, url)
    if item:
        # Een eigen selector voor de rijen: de kolommen zoals bij het herkennen
        own = si.table_for(page, item, url)
        if own is None or not own.columns:
            return {"error": "empty", "title": title, "tables": [t.public() for t in found],
                    "pick": -1, "item": item, "next_candidates": candidates}  # fmt: skip
        chosen, pick = own, -1
    elif not found:
        return {"error": "no_table", "title": title, "next_candidates": candidates}
    else:
        pick = min(pick_, len(found) - 1)
        chosen = found[pick]
    return {
        "title": title,
        "tables": [t.public() for t in found],
        "pick": pick,
        "item": chosen.selector,
        "columns": [c.public() for c in chosen.columns],
        "rows": si.rows_of(chosen, url),
        "found": len(chosen.rows),
        "next": candidates[0] if candidates else None,
        "next_candidates": candidates,
    }
