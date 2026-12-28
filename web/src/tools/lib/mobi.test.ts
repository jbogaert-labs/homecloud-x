import { describe, expect, it } from "vitest";
import { docToMobi, docToText, plain, readDoc, writeDoc, type Doc, type OutFormat } from "./ebook";
import fixture from "./mobi.fixture.json";
import { DrmError, packPalm, readMobi, trimRecord, unpackPalm } from "./mobi";

const enc = new TextEncoder();
const dec = new TextDecoder();
const bytes = (b64: string) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
const PNG = bytes("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==");

const BOOK: Doc = {
  title: "Zeeën & meren",
  author: "Ana Voorbeeld",
  cover: "omslag",
  images: new Map([
    ["plaat", { mime: "image/png", data: PNG }],
    ["omslag", { mime: "image/png", data: Uint8Array.from([...PNG, 0]) }],
  ]),
  blocks: [
    { kind: "h1", runs: [{ text: "Eén" }] },
    { kind: "img", runs: [{ text: "Een plaat" }], src: "plaat" },
    // Meer dan één record van 4096 bytes, met tekens van 2 en 3 bytes op elke plek
    ...Array.from({ length: 300 }, (_, i) => ({ kind: "p" as const, runs: [{ text: `Alinea ${i}: zeeën, €${i} en ’t meer${"x".repeat(i % 5)}.` }] })),
    { kind: "h1", runs: [{ text: "Twee" }] },
    { kind: "li", runs: [{ text: "a" }] },
  ],
};

/** Een MOBI met deze records na record 0. */
function palmDb(head: (v: DataView) => void, recs: Uint8Array[]): Uint8Array {
  const r0 = new Uint8Array(248);
  const v = new DataView(r0.buffer);
  r0.set(enc.encode("MOBI"), 16);
  v.setUint32(20, 232);
  v.setUint32(28, 65001);
  v.setUint32(36, 6);
  head(v);
  const all = [r0, ...recs];
  const db = new Uint8Array(78 + all.length * 8 + all.reduce((n, r) => n + r.length, 0));
  const d = new DataView(db.buffer);
  db.set(enc.encode("BOOKMOBI"), 60);
  d.setUint16(76, all.length);
  let at = 78 + all.length * 8;
  all.forEach((r, i) => {
    d.setUint32(78 + i * 8, at);
    db.set(r, at);
    at += r.length;
  });
  return db;
}

describe("PalmDoc", () => {
  it("comprimeert en leest terug", () => {
    const text = enc.encode("De zee, de zee \u0001\u0002 klotst voort € in eindeloze deining. ".repeat(50));
    const packed = packPalm(text);
    expect(packed.length).toBeLessThan(text.length / 3);
    expect(unpackPalm(packed)).toEqual(text);
    const noise = Uint8Array.from({ length: 4096 }, (_, i) => (i * i * 7919) >> 5);
    expect(unpackPalm(packPalm(noise))).toEqual(noise);
  });

  it("haalt de staart van een record weg", () => {
    // Vlag 1 (een half teken: 1 byte + de teller) en vlag 2 (3 bytes, met de lengte achteraan)
    expect(dec.decode(trimRecord(Uint8Array.from([...enc.encode("tekst"), 0xac, 1, 9, 9, 0x83]), 3))).toBe("tekst");
  });
});

describe("Kindle-boeken", () => {
  for (const kind of ["mobi", "azw3"] as const) {
    it(`leest een ${kind} van calibre`, async () => {
      const d = await readDoc("mobi", bytes(fixture[kind]), `x.${kind}`);
      expect([d.title, d.author]).toEqual(["Zeeën & meren", "Ana Voorbeeld"]);
      expect(d.blocks.slice(0, 5)).toEqual([
        { kind: "h1", runs: [{ text: "Één" }] },
        { kind: "p", runs: [{ text: "Een " }, { text: "vet", b: true }, { text: " en " }, { text: "schuin", i: true }, { text: " woord met €." }] },
        { kind: "img", runs: kind === "azw3" ? [{ text: "Blauw" }] : [], src: expect.any(String) },
        { kind: "p", runs: [{ text: "Alinea 0 gaat over de zeeën, €0 en ’t meer." }] },
        { kind: "p", runs: [{ text: "Alinea 1 gaat over de zeeën, €1 en ’t meer." }] },
      ]);
      expect(d.blocks.slice(9, 14).map((b) => [b.kind, plain(b)])).toEqual([
        ["h1", "Twee"],
        ["li", "a"],
        ["li", "b"],
        ["quote", "Citaat"],
        ["p", "Einde."],
      ]);
      expect(d.images?.get(d.cover ?? "")?.mime).toMatch(/^image\/(jpeg|png)$/);
      expect(d.images?.has(d.blocks[2].src ?? "")).toBe(true);
    });
  }

  it("schrijft MOBI: tekst, afbeeldingen, omslag en een inhoudsopgave die klopt", async () => {
    const file = await docToMobi(BOOK, "nl", async (p) => p.data);
    const d = await readDoc("mobi", file);
    expect([d.title, d.author]).toEqual([BOOK.title, BOOK.author]);
    expect(d.blocks.slice(0, BOOK.blocks.length).map((b) => [b.kind, plain(b)])).toEqual(BOOK.blocks.map((b) => [b.kind, plain(b)]));
    expect(d.images?.get(d.blocks[1].src ?? "")?.data).toEqual(PNG);
    expect(d.images?.get(d.cover ?? "")?.data.length).toBe(PNG.length + 1);
    expect(d.blocks.slice(-3).map(plain)).toEqual(["Inhoud", "Eén", "Twee"]);
    const html = enc.encode(readMobi(file).html.replace(/src="rec:(\d+)"/g, (_, n: string) => `recindex="${n.padStart(5, "0")}"`));
    const at = [...dec.decode(html).matchAll(/filepos=(\d{10})/g)].map((m) => dec.decode(html.subarray(Number(m[1]), Number(m[1]) + 14)));
    expect(at).toEqual(["<h2>Inhoud</h2>".slice(0, 14), "<h1>Eén</h1>".padEnd(13, "\n"), "<h1>Twee</h1>\n"]);
  });

  it("weigert een beveiligd of kapot boek", () => {
    expect(() => readMobi(palmDb((v) => v.setUint16(12, 2), []))).toThrow(DrmError);
    expect(() => readMobi(enc.encode("geen boek".repeat(50)))).toThrow();
    const good = bytes(fixture.mobi);
    for (let n = 0; n < good.length; n += 997) {
      try {
        readMobi(good.slice(0, n));
      } catch (e) {
        expect(e).toBeInstanceOf(Error);
      }
    }
  });

  it("leest HUFF/CDIC, ook een woord dat zelf gecomprimeerd is", () => {
    // Alle codes 10 bits; woord 0 = "zee ", 1 = "€", 2 = (code 0, code 1)
    const huff = new Uint8Array(24 + 1024 + 256);
    const h = new DataView(huff.buffer);
    huff.set(enc.encode("HUFF"));
    h.setUint32(4, 24);
    h.setUint32(8, 24);
    h.setUint32(12, 1048);
    for (let i = 0; i < 256; i++) h.setUint32(24 + i * 4, 10);
    for (let i = 0; i < 32; i++) h.setUint32(1048 + i * 8, i < 9 ? 2 ** (i + 1) : 0);
    h.setUint32(1048 + 9 * 8 + 4, 1023);
    const pack = (words: number[]) => {
      const bits = words.map((w) => (1023 - w).toString(2).padStart(10, "0")).join("");
      return Uint8Array.from(bits.match(/.{1,8}/g) ?? [], (b) => parseInt(b.padEnd(8, "0"), 2));
    };
    const words: [Uint8Array, boolean][] = [
      [enc.encode("zee "), true],
      [enc.encode("€"), true],
      [pack([0, 1]), false],
    ];
    const cdic = new Uint8Array(100);
    const c = new DataView(cdic.buffer);
    cdic.set(enc.encode("CDIC"));
    c.setUint32(4, 16);
    c.setUint32(8, 3);
    c.setUint32(12, 2);
    let at = 6;
    words.forEach(([w, plainWord], i) => {
      c.setUint16(16 + i * 2, at);
      c.setUint16(16 + at, w.length | (plainWord ? 0x8000 : 0));
      cdic.set(w, 18 + at);
      at += 2 + w.length;
    });
    const file = palmDb(
      (v) => {
        v.setUint16(0, 17480);
        v.setUint16(8, 1);
        v.setUint32(112, 2);
        v.setUint32(116, 2);
      },
      [pack([2, 0, 2, 1]), huff, cdic],
    );
    expect(readMobi(file).html).toBe("zee €zee zee €€");
  });

  it("maakt van een paginasprong met een korte regel een hoofdstuk", async () => {
    const text = enc.encode("<p>Deel 1</p><p>a</p><mbp:pagebreak/><p>Deel 2</p><p>b</p>");
    const d = await readDoc("mobi", palmDb((v) => (v.setUint16(0, 1), v.setUint16(8, 1)), [text]), "boek.mobi");
    expect(d.title).toBe("boek");
    expect(d.blocks.map((b) => b.kind)).toEqual(["h1", "p", "h1", "p"]);
  });
});

describe("afbeeldingen gaan mee", () => {
  for (const format of ["epub", "docx", "fb2", "html"] as OutFormat[]) {
    it(format, async () => {
      const d = await readDoc(format, await writeDoc(BOOK, format), `x.${format}`);
      const img = d.blocks.find((b) => b.kind === "img");
      expect(d.images?.get(img?.src ?? "")?.data).toEqual(PNG);
      if (format === "epub" || format === "fb2") expect(d.images?.get(d.cover ?? "")?.data.length).toBe(PNG.length + 1);
    });
  }

  it("in tekst de omschrijving, en een omslag in SVG", async () => {
    expect(docToText(BOOK)).toContain("[Een plaat]");
    const uri = `data:image/png;base64,${btoa(String.fromCharCode(...PNG))}`;
    const d = await readDoc("html", enc.encode(`<body><svg viewBox="0 0 1 1"><image width="1" xlink:href="${uri}"/></svg><p>x</p></body>`));
    expect(d.blocks.map((b) => b.kind)).toEqual(["img", "p"]);
  });
});
