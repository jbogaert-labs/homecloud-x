import { describe, expect, it } from "vitest";
import en from "../../i18n/areas/tools.en";
import nl from "../../i18n/areas/tools.nl";
import { customFields, defaults, parseToc, PDF_OPS, request, sortSources, tocToText } from "./PdfTool";

describe("PDF-verzoek: boekje, 6/9 per vel, aanvullen (ronde 17)", () => {
  it("boekje alleen bij 2 per vel", () => {
    const o = { ...defaults("nup"), booklet: true };
    expect(request("nup", o).opts).toEqual({ n: 2, size: "a4", booklet: true });
    expect(request("nup", { ...o, perSheet: 9 }).opts).toEqual({ n: 9, size: "a4" });
  });

  it("aanvullen tot een veelvoud vervangt na welke pagina's", () => {
    const o = defaults("add_blank");
    expect(request("add_blank", o).opts).toEqual({ spec: "", count: o.count });
    expect(request("add_blank", { ...o, toMultiple: 4 }).opts).toEqual({ to_multiple: 4 });
  });
});

describe("bladwijzers als tekst", () => {
  it("heen en terug, met inspringen per niveau", () => {
    const text = tocToText([
      { title: "Inleiding", level: 0, page: 1 },
      { title: "A | B", level: 1, page: 3 },
      { title: "Zonder pagina", level: 0, page: null },
    ]);
    expect(text).toBe("Inleiding | 1\n  A / B | 3");
    expect(parseToc(text)).toEqual([
      { title: "Inleiding", level: 1, page: 1 },
      { title: "A / B", level: 2, page: 3 },
    ]);
    expect(request("bookmarks", { ...defaults("bookmarks"), tocText: text }).opts.toc).toHaveLength(2);
  });
  it("leeg mag, fouten niet", () => {
    expect(parseToc("\n\n")).toEqual([]);
    expect(parseToc("Zonder nummer")).toBeNull();
    expect(parseToc("    Te diep | 1")).toBeNull();
  });
});

describe("the options that came with the Stirling-PDF comparison", () => {
  it("compress keeps the text by default, and can aim for a size", () => {
    const o = defaults("compress");
    expect(request("compress", o).opts).toEqual({ mode: "images", dpi: 120, quality: 70 });
    expect(request("compress", { ...o, compressMode: "pages", target: true, targetSize: 2, targetUnit: "mb", gray: true }).opts).toEqual({ mode: "pages", target_kb: 2048, gray: true });
    expect(request("compress", { ...o, target: true, targetSize: 500, targetUnit: "kb" }).opts).toEqual({ mode: "images", target_kb: 500 });
  });

  it("page numbers and a watermark carry how they look", () => {
    const numbers = request("numbers", { ...defaults("numbers"), digits: 6, bold: true, spec: "2-" });
    expect(numbers).toEqual({
      op: "stamp",
      opts: { kind: "numbers", text: "{n} / {total}", position: "bottom-center", size: 11, start: 1, digits: 6, margin: 10, color: "#5a5a5a", font: "helvetica", bold: true, spec: "2-" },
    });
    const mark = defaults("watermark");
    expect(request("watermark", mark).opts).not.toHaveProperty("rotation");
    expect(request("watermark", { ...mark, slant: "flat" }).opts).toMatchObject({ rotation: 0 });
    expect(request("watermark", { ...mark, slant: "own", rotation: 30, tile: true }).opts).toMatchObject({ rotation: 30, tile: true, kind: "text" });
  });

  it("split in parts and at blank pages", () => {
    const o = defaults("split");
    expect(request("split", { ...o, mode: "parts", parts: 3 }).opts).toEqual({ mode: "parts", n: 3 });
    expect(request("split", { ...o, mode: "blank", ignoreText: true }).opts).toEqual({ mode: "blank", level: 0.5, ignore_text: true });
    expect(request("split", { ...o, mode: "size", maxMb: 5 })).toEqual({ op: "split_size", opts: { max_mb: 5 } });
  });

  it("crop by margins, by the content or by a box", () => {
    const o = defaults("crop");
    expect(request("crop", { ...o, top: 5 }).opts).toEqual({ top: 5, right: 0, bottom: 0, left: 0, spec: "" });
    expect(request("crop", { ...o, cropMode: "auto" }).opts).toEqual({ auto: true, margin: 5, spec: "" });
    const box = { page: 3, x: 0.1, y: 0.2, w: 0.5, h: 0.6 };
    expect(request("crop", { ...o, cropMode: "box", cropBox: [box] }).opts).toEqual({ box: { x: 0.1, y: 0.2, w: 0.5, h: 0.6 }, spec: "" });
  });

  it("per sheet in a grid of your own, scale to any size", () => {
    expect(request("nup", { ...defaults("nup"), grid: true, cols: 3, rows: 2, border: true, paper: "a3" }).opts).toEqual({ cols: 3, rows: 2, size: "a3", border: true });
    const o = defaults("scale");
    expect(request("scale", o).opts).toEqual({ size: "a4", landscape: undefined });
    expect(request("scale", { ...o, paper: "a5", orient: "landscape", zoom: 90 }).opts).toEqual({ size: "a5", landscape: true, zoom: 90 });
    expect(request("scale", { ...o, paper: "custom", customW: 100, customH: 150 }).opts).toEqual({ size: "custom", width: 100, height: 150 });
    expect(request("scale", { ...o, paper: "keep", zoom: 80 }).opts).toEqual({ size: "keep", zoom: 80 });
  });

  it("pages in a ready-made order", () => {
    const o = { ...defaults("pages"), spec: "1-3" };
    expect(request("pages", o).opts).toEqual({ spec: "1-3" });
    expect(request("pages", { ...o, pageOrder: "duplex" }).opts).toEqual({ order: "duplex" });
    expect(request("pages", { ...o, pageOrder: "duplicate", copies: 3 }).opts).toEqual({ order: "duplicate", copies: 3 });
  });

  it("images: formats, colour, one TIFF or a comic book", () => {
    const o = defaults("to_images");
    expect(request("to_images", o).opts).toEqual({ format: "png", dpi: 150, spec: "" });
    expect(request("to_images", { ...o, format: "webp", imgColor: "gray" }).opts).toEqual({ format: "webp", dpi: 150, spec: "", color: "gray" });
    expect(request("to_images", { ...o, imgOut: "tiff" }).opts).toEqual({ format: "tiff", dpi: 150, spec: "", one: true });
    expect(request("to_images", { ...o, format: "jpg", imgOut: "cbz" }).opts).toEqual({ format: "jpg", dpi: 150, spec: "", archive: "cbz" });
  });

  it("redact with patterns, whole pages and a colour", () => {
    const o = { ...defaults("redact"), text: "geheim\n\\d+" };
    expect(request("redact", o).opts).toEqual({ find: ["geheim", "\\d+"], match_case: false, boxes: [] });
    expect(request("redact", { ...o, regex: true, wholeWords: true, redactPages: " 2, 4 ", color: "#ffffff" }).opts).toEqual({
      find: ["geheim", "\\d+"],
      match_case: false,
      boxes: [],
      regex: true,
      pages: "2, 4",
      color: "#ffffff",
    });
  });

  it("metadata with dates and fields of your own", () => {
    const o = { ...defaults("metadata"), created: " 2026-12-28 ", customText: "Afdeling = Boekhouding\nOud\n = niets" };
    expect(customFields("Afdeling = Boekhouding\nOud\n = niets")).toEqual({ Afdeling: "Boekhouding", Oud: "" });
    expect(request("metadata", o).opts).toMatchObject({ title: "", created: "2026-12-28", custom: { Afdeling: "Boekhouding", Oud: "" } });
    expect(request("metadata", defaults("metadata")).opts).not.toHaveProperty("custom");
  });

  it("the new tools", () => {
    expect(request("auto_rotate", defaults("auto_rotate"))).toEqual({ op: "auto_rotate", opts: {} });
    expect(request("auto_rotate", { ...defaults("auto_rotate"), scans: false }).opts).toEqual({ scans: false });
    expect(request("sections", defaults("sections")).opts).toEqual({ cols: 2, rows: 1, spec: "" });
    expect(request("remove_attachments", { ...defaults("remove_attachments"), removeNames: "a.txt\n\n b.zip " }).opts).toEqual({ remove: ["a.txt", "b.zip"] });
    expect(request("remove_attachments", defaults("remove_attachments")).opts).toEqual({});
    expect(request("form_fill", { ...defaults("form_fill"), values: { naam: "Jonas", akkoord: true }, flattenForm: true }).opts).toEqual({
      values: { naam: "Jonas", akkoord: true },
      flatten: true,
    });
    expect(request("add_qr", { ...defaults("add_qr"), qr: " https://example.com " }).opts).toEqual({
      qr: "https://example.com",
      position: "bottom-right",
      width: 25,
      margin: 10,
      opacity: 1,
      spec: "",
    });
    const items = [
      { page: 1, x: 0.1, y: 0.2, text: "Gezien" },
      { page: 2, x: 0.5, y: 0.5, text: "  " },
    ];
    expect(request("add_text", { ...defaults("add_text"), items }).opts).toEqual({ items: [items[0]], size: 11, color: "#000000", font: "helvetica" });
    expect(request("deskew", defaults("deskew"))).toEqual({ op: "deskew", opts: { spec: "" } });
    expect(request("attach", { ...defaults("attach"), portfolio: true }).opts).toEqual({ portfolio: true });
    expect(request("overlay", { ...defaults("overlay"), overlayOrder: "interleave" }).opts).toEqual({ mode: "over", repeat: "cycle", order: "interleave" });
    expect(request("merge", { ...defaults("merge"), toc: true }).opts).toEqual({ spec: "", toc: true });
  });

  it("every tool has a name and a description in both languages", () => {
    for (const op of PDF_OPS) {
      for (const dict of [nl, en]) {
        const item = (dict.items as Record<string, { name: string; desc: string }>)[`pdf-${op}`];
        expect(item?.name, op).toBeTruthy();
        expect(item?.desc, op).toBeTruthy();
      }
    }
    expect(new Set(PDF_OPS).size).toBe(PDF_OPS.length);
  });

  it("sources by name and by date", () => {
    const list = [
      { name: "scan 10.pdf", changed: 30 },
      { name: "Scan 2.pdf", changed: 10 },
      { name: "brief.pdf", changed: 20 },
    ];
    expect(sortSources(list, "name").map((s) => s.name)).toEqual(["brief.pdf", "Scan 2.pdf", "scan 10.pdf"]);
    expect(sortSources(list, "date").map((s) => s.name)).toEqual(["Scan 2.pdf", "brief.pdf", "scan 10.pdf"]);
    expect(list[0].name).toBe("scan 10.pdf"); // the list itself is left alone
  });
});
