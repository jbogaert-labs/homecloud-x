import { describe, expect, it } from "vitest";
import type { FileNode } from "../../api";
import { blocked, freeName, MAX_STEPS, parseSequences, pdfsOf, runnable, type Step } from "./PdfSequence";

const step = (op: string): Step => ({ tool: op, op, opts: {} });
const seq = (...ops: string[]) => ({ name: "x", steps: ops.map(step) });

describe("PDF sequences", () => {
  it("nothing follows a step that gives no PDF", () => {
    expect(blocked(seq("compress"))).toBeNull();
    expect(blocked(seq("compress", "text"))).toBe("final");
    expect(blocked({ name: "x", steps: Array.from({ length: MAX_STEPS }, () => step("rotate")) })).toBe("full");
    expect(runnable(seq("compress", "text"))).toBe(true);
    expect(runnable(seq("text", "compress"))).toBe(false);
    expect(runnable(seq())).toBe(false);
  });

  it("a second run of a folder leaves the earlier results alone", () => {
    const node = (name: string, kind = "file") => ({ id: name, name, kind }) as FileNode;
    const names = ["a.pdf", "B.PDF", "a (bewerkt).pdf", "a (bewerkt, p1-2).pdf", "a (bewerkt) (2).pdf", "bewerkt.pdf", "a.txt"];
    expect(pdfsOf([...names.map((n) => node(n)), node("map.pdf", "dir")]).map((n) => n.name)).toEqual(["a.pdf", "B.PDF", "bewerkt.pdf"]);
  });
});

describe("sequences to and from a file", () => {
  const one = { name: " Scans klaarmaken ", steps: [{ tool: "compress", op: "compress", opts: { mode: "images" } }] };

  it("reads one sequence, a list or the stored shape", () => {
    const clean = [{ name: "Scans klaarmaken", steps: one.steps }];
    expect(parseSequences(JSON.stringify(one))).toEqual(clean);
    expect(parseSequences(JSON.stringify([one, one]))).toHaveLength(2);
    expect(parseSequences(JSON.stringify({ items: [one] }))).toEqual(clean);
  });

  it("refuses what is not a sequence", () => {
    expect(parseSequences("geen json")).toBeNull();
    expect(parseSequences("[]")).toBeNull();
    expect(parseSequences(JSON.stringify({ name: "x", steps: [] }))).toBeNull();
    expect(parseSequences(JSON.stringify({ name: "", steps: one.steps }))).toBeNull();
    expect(parseSequences(JSON.stringify({ name: "x", steps: [{ tool: "Compress!", op: "compress", opts: {} }] }))).toBeNull();
    expect(parseSequences(JSON.stringify({ name: "x", steps: [{ tool: "compress", op: "compress", opts: [] }] }))).toBeNull();
    expect(parseSequences(JSON.stringify({ name: "x", steps: Array.from({ length: MAX_STEPS + 1 }, () => one.steps[0]) }))).toBeNull();
  });

  it("gives an imported sequence a name that is free", () => {
    expect(freeName("Scan", [])).toBe("Scan");
    expect(freeName("Scan", ["Scan"])).toBe("Scan (2)");
    expect(freeName("Scan", ["Scan", "Scan (2)"])).toBe("Scan (3)");
  });
});
