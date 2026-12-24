import { describe, expect, it } from "vitest";
import type { FileNode } from "../../api";
import { blocked, MAX_STEPS, pdfsOf, runnable, type Step } from "./PdfSequence";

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
