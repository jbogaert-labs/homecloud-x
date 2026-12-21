import { describe, expect, it } from "vitest";
import {
  align,
  boundaryPoint,
  distribute,
  emptyDiagram,
  fromDrawio,
  History,
  linkSvg,
  makeLink,
  makeShape,
  midpoint,
  pageSvg,
  parseDiagram,
  plainLabel,
  route,
  type Shape,
  shapePath,
  shapeSvg,
  SHAPE_TYPES,
  simplify,
  wrapText,
} from "./model";

function at(type: Shape["type"], x: number, y: number, w = 100, h = 50): Shape {
  return { ...makeShape(type, 0, 0), x, y, w, h };
}

describe("meetkunde", () => {
  it("rand van rechthoek, ellips en ruit", () => {
    const r = at("rect", 0, 0, 100, 50);
    expect(boundaryPoint(r, { x: 500, y: 25 })).toEqual({ x: 100, y: 25 });
    expect(boundaryPoint(r, { x: 50, y: -100 })).toEqual({ x: 50, y: 0 });
    const e = at("ellipse", 0, 0, 100, 50);
    expect(boundaryPoint(e, { x: 50, y: 500 }).y).toBeCloseTo(50);
    const d = at("diamond", 0, 0, 100, 100);
    const p = boundaryPoint(d, { x: 200, y: 200 });
    expect(p.x).toBeCloseTo(75);
    expect(p.y).toBeCloseTo(75);
  });

  it("haakse verbinding: van zijkant naar zijkant met twee knikken", () => {
    const a = at("rect", 0, 0);
    const b = at("rect", 400, 50);
    const shapes = new Map([a, b].map((s) => [s.id, s]));
    const l = makeLink({ shape: a.id, x: 0, y: 0 }, { shape: b.id, x: 0, y: 0 });
    const pts = route(l, shapes);
    expect(pts[0]).toEqual({ x: 100, y: 25 });
    expect(pts[pts.length - 1]).toEqual({ x: 400, y: 75 });
    expect(pts).toHaveLength(4);
    // Recht: van rand tot rand
    const straight = route({ ...l, style: "straight" }, shapes);
    expect(straight).toHaveLength(2);
    expect(midpoint([{ x: 0, y: 0 }, { x: 10, y: 0 }, { x: 10, y: 10 }])).toEqual({ x: 10, y: 0 });
  });

  it("punten op één lijn vallen weg", () => {
    expect(simplify([{ x: 0, y: 0 }, { x: 5, y: 0 }, { x: 10, y: 0 }, { x: 10, y: 0 }])).toEqual([{ x: 0, y: 0 }, { x: 10, y: 0 }]);
  });

  it("uitlijnen en verdelen", () => {
    const s = [at("rect", 0, 0, 10, 10), at("rect", 50, 30, 20, 10), at("rect", 200, 5, 10, 10)];
    expect(align(s, "left").map((x) => x.x)).toEqual([0, 0, 0]);
    expect(align(s, "bottom").map((x) => x.y + x.h)).toEqual([40, 40, 40]);
    const d = distribute(s, "h");
    // Gelijke tussenruimte: van 0 tot 210 met breedtes 10+20+10 → twee keer 85
    expect(d.map((x) => x.x)).toEqual([0, 95, 200]);
  });

  it("elke vorm heeft een pad, tekst wordt afgebroken", () => {
    for (const type of SHAPE_TYPES) expect(shapePath(at(type, 0, 0))).toMatch(/^M/);
    expect(wrapText("een twee drie vier", 50, 14)).toEqual(["een", "twee", "drie", "vier"]);
    expect(wrapText("a\nb", 200, 14)).toEqual(["a", "b"]);
  });
});

describe("SVG en bestand", () => {
  it("een pagina als SVG: tekst ge-escaped, pijlpunt, achtergrond", () => {
    const a = { ...at("rect", 0, 0), text: "<script>&" };
    const b = at("ellipse", 300, 0);
    const l = { ...makeLink({ shape: a.id, x: 0, y: 0 }, { shape: b.id, x: 0, y: 0 }), text: "ja" };
    const svg = pageSvg({ name: "p", shapes: [a, b], links: [l] });
    expect(svg).toContain("&lt;script&gt;&amp;");
    expect(svg).not.toContain("<script>");
    expect(svg).toContain('marker-end="url(#m-arrow-334155)"');
    expect(svg).toContain(">ja</text>");
    expect(svg).toMatch(/^<svg xmlns="http:\/\/www.w3.org\/2000\/svg" width="440" height="90"/);
  });

  it(".diagram inlezen: onbekende vormen weg, geen diagram = fout", () => {
    const d = emptyDiagram();
    d.pages[0].shapes.push(at("rect", 0, 0), { ...at("rect", 0, 0), type: "raar" as Shape["type"] });
    const back = parseDiagram(JSON.stringify(d));
    expect(back.pages[0].shapes).toHaveLength(1);
    expect(() => parseDiagram('{"a":1}')).toThrow();
  });

  it("ongedaan maken en opnieuw", () => {
    const h = new History();
    const a = emptyDiagram("a");
    const b = emptyDiagram("b");
    h.push(a);
    expect(h.undo(b)?.pages[0].name).toBe("a");
    expect(h.redo(a)?.pages[0].name).toBe("b");
    h.push(b);
    h.dropLast();
    expect(h.canUndo).toBe(true);
    h.dropLast();
    expect(h.canUndo).toBe(false);
  });
});

const DRAWIO = `<mxfile><diagram name="Proces" id="x"><mxGraphModel><root>
<mxCell id="0"/><mxCell id="1" parent="0"/>
<mxCell id="a" value="&lt;b&gt;Start&lt;/b&gt;&lt;br&gt;hier" style="ellipse;whiteSpace=wrap;fillColor=#dae8fc;strokeColor=#6c8ebf;" vertex="1" parent="1"><mxGeometry x="10" y="20" width="120" height="60" as="geometry"/></mxCell>
<mxCell id="b" value="Klaar?" style="rhombus;fontStyle=1;" vertex="1" parent="1"><mxGeometry x="200" y="20" width="80" height="80" as="geometry"/></mxCell>
<mxCell id="g" value="Groep" style="swimlane;" vertex="1" parent="1"><mxGeometry x="400" y="0" width="200" height="200" as="geometry"/></mxCell>
<mxCell id="c" value="DB" style="shape=cylinder3;" vertex="1" parent="g"><mxGeometry x="20" y="40" width="60" height="80" as="geometry"/></mxCell>
<mxCell id="e" value="ja" style="edgeStyle=orthogonalEdgeStyle;endArrow=open;dashed=1;" edge="1" parent="1" source="a" target="b"><mxGeometry relative="1" as="geometry"/></mxCell>
</root></mxGraphModel></diagram></mxfile>`;

describe("draw.io", () => {
  it("platte XML: vormen, kleuren, groep, verbinding", async () => {
    const d = await fromDrawio(DRAWIO);
    const p = d.pages[0];
    expect(p.name).toBe("Proces");
    const by = new Map(p.shapes.map((s) => [s.text, s]));
    expect(by.get("Start\nhier")?.type).toBe("ellipse");
    expect(by.get("Start\nhier")?.fill).toBe("#dae8fc");
    expect(by.get("Klaar?")?.type).toBe("diamond");
    expect(by.get("Klaar?")?.bold).toBe(true);
    expect(by.get("Groep")?.type).toBe("container");
    // In de groep: x/y ten opzichte van de groep
    expect(by.get("DB")).toMatchObject({ type: "cylinder", x: 420, y: 40 });
    expect(p.links).toHaveLength(1);
    expect(p.links[0]).toMatchObject({ text: "ja", style: "orthogonal", end: "open", dash: true });
    expect(p.links[0].from.shape).toBe(by.get("Start\nhier")?.id);
  });

  it("gecomprimeerd (deflate-raw + base64)", async () => {
    const inner = /<mxGraphModel>[\s\S]*<\/mxGraphModel>/.exec(DRAWIO)?.[0] ?? "";
    const raw = new TextEncoder().encode(encodeURIComponent(inner));
    const out = new Uint8Array(await new Response(new Blob([raw]).stream().pipeThrough(new CompressionStream("deflate-raw"))).arrayBuffer());
    const packed = btoa(String.fromCharCode(...out));
    const d = await fromDrawio(`<mxfile><diagram name="Z">${packed}</diagram></mxfile>`);
    expect(d.pages[0].shapes).toHaveLength(4);
  });

  it("labels zonder HTML; leeg bestand = fout", async () => {
    expect(plainLabel("a<div>b</div>c&nbsp;d")).toBe("a\nb\nc d");
    await expect(fromDrawio("<mxfile></mxfile>")).rejects.toThrow();
  });
});

describe("a diagram from someone else cannot add markup (security review MP-02)", () => {
  const evil = '1"/><foreignObject><iframe srcdoc="<script>alert(1)</script>"></iframe></foreignObject><path d="';
  const file = (shape: Record<string, unknown>, link: Record<string, unknown> = {}) =>
    JSON.stringify({
      format: "platform-diagram",
      version: 1,
      pages: [
        {
          name: "p",
          shapes: [{ id: "s1", type: "rect", x: 0, y: 0, w: 100, h: 50, text: "a", fill: "#fff", stroke: "#000", textColor: "#000", fontSize: 14, strokeWidth: 1, dash: false, ...shape }],
          links: [{ id: "l1", from: { shape: "s1", x: 0, y: 0 }, to: { x: 200, y: 200 }, style: "straight", start: "none", end: "arrow", text: "", stroke: "#000", strokeWidth: 1, dash: false, ...link }],
        },
      ],
    });

  it.each(["x", "y", "w", "h", "fontSize", "strokeWidth"])("a string in the number field %s", (field) => {
    const d = parseDiagram(file({ [field]: evil }, { strokeWidth: evil }));
    const page = d.pages[0];
    const map = new Map(page.shapes.map((s) => [s.id, s]));
    const svg = shapeSvg(page.shapes[0]) + linkSvg(page.links[0], map) + pageSvg(page);
    expect(svg).not.toContain("foreignObject");
    expect(svg).not.toContain("<script");
    expect(typeof (page.shapes[0] as unknown as Record<string, unknown>)[field]).toBe("number");
  });

  it("arrow heads, style, align, ids and ends are checked too", () => {
    const d = parseDiagram(file({ align: evil, id: "s1" }, { start: evil, end: evil, style: evil, from: { shape: "s1", x: evil, y: 0 } }));
    const page = d.pages[0];
    const l = page.links[0];
    expect([l.start, l.end, l.style]).toEqual(["none", "arrow", "orthogonal"]);
    expect(l.from.x).toBe(0);
    expect(page.shapes[0].align).toBe("center");
    expect(pageSvg(page)).not.toContain("foreignObject");
    // An id that is not a plain id: the shape is left out
    expect(parseDiagram(file({ id: evil })).pages[0].shapes).toEqual([]);
  });

  it("the string builders do not trust their input either", () => {
    const s = { ...makeShape("rect", 0, 0, "x"), strokeWidth: evil, x: evil } as unknown as Shape;
    expect(shapeSvg(s)).not.toContain("foreignObject");
    const l = { ...makeLink({ x: 0, y: 0 }, { x: 9, y: 9 }), strokeWidth: evil, end: evil } as unknown as ReturnType<typeof makeLink>;
    expect(linkSvg(l, new Map())).not.toContain("foreignObject");
  });

  it("a normal diagram keeps its values", () => {
    const d = parseDiagram(file({ x: 12.5, fontSize: 18, bold: true, align: "left" }));
    expect(d.pages[0].shapes[0]).toMatchObject({ x: 12.5, fontSize: 18, bold: true, align: "left", strokeWidth: 1 });
  });
});
