// Winkelkaarten: het nummer bij het codetype, elke getoonde code weer inlezen, en welke kaart bij
// een boodschappenlijst hoort. Alle nummers zijn verzonnen. Maken (bwip-js) en lezen (ZXing) zijn
// twee losse bibliotheken: een fout in de ene valt op in de andere.
import { describe, expect, it } from "vitest";
import fixture from "./codes.fixture.json";
import { CardCodeError, CODES, type Code, fits, guess, normal, readable } from "./codes";
import { readPixels } from "./decode";
import { encode, pixels } from "./encode";
import { type Card, cardForList, colorOf, group, inkOn, matchList } from "./model";

interface Case {
  code: string;
  number: string;
  ok?: string;
  error?: string;
}
const cases = fixture as Case[];

describe("het nummer past in het codetype", () => {
  it.each(cases.map((c) => [c.code, c.number.slice(0, 40), c] as const))("%s %j", (_code, _n, c) => {
    if (c.ok !== undefined) {
      expect(normal(c.code, c.number)).toBe(c.ok);
      return;
    }
    expect(() => normal(c.code, c.number)).toThrow(new CardCodeError(c.error!));
  });
});

describe("wat getoond wordt, scant als hetzelfde nummer en hetzelfde type", () => {
  const good = cases.filter((c) => c.ok !== undefined);
  it("elk codetype komt aan bod", () => {
    expect(new Set(good.map((c) => c.code))).toEqual(new Set(CODES));
  });
  const more: Case[] = [
    { code: "code128", number: "99" },
    { code: "code128", number: "000000000000000001" },
    { code: "code39", number: "0123456789" },
    { code: "itf", number: "00000000000000000018" },
    { code: "qr", number: "0".repeat(300) },
    { code: "aztec", number: "0123456789".repeat(8) },
    { code: "pdf417", number: "0123456789".repeat(8) },
    { code: "datamatrix", number: "0123456789".repeat(4) },
  ];
  it.each([...good, ...more].map((c) => [c.code, c.number.slice(0, 40), c] as const))("%s %j", (code, _n, c) => {
    const m = encode(code as Code, c.number);
    for (const px of [2, 3]) {
      expect(readPixels(pixels(m, px, 90), true)).toEqual({ code, number: normal(code, c.number) });
    }
  });

  it("een gekantelde kaart en licht op donker lezen ook", () => {
    const { width, height, data } = pixels(encode("ean13", "2000001234563"), 3, 120);
    const turned = new Uint8ClampedArray(data.length);
    for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) turned.set(data.subarray((y * width + x) * 4, (y * width + x) * 4 + 4), (x * height + (height - 1 - y)) * 4);
    expect(readPixels({ width: height, height: width, data: turned }, true)?.number).toBe("2000001234563");
    const dark = data.map((v, i) => (i % 4 === 3 ? 255 : 255 - v));
    expect(readPixels({ width, height, data: dark }, true)?.number).toBe("2000001234563");
  });

  it("een leeg beeld is geen kaart", () => {
    expect(readPixels({ width: 200, height: 100, data: new Uint8ClampedArray(200 * 100 * 4).fill(255) }, true)).toBeNull();
  });

  it("een streepjescode is één rij, met een witte rand van minstens 11 modules", () => {
    const m = encode("ean13", "2000001234563");
    expect([m.width, m.height, m.linear]).toEqual([95, 1, true]);
    expect(m.quiet).toBeGreaterThanOrEqual(11);
  });
});

describe("typen", () => {
  it("raadt het type", () => {
    expect(["2000001234563", "20001230", "012345678905", "2000001234564", "TEST-1", "café"].map(guess)).toEqual(["ean13", "ean8", "ean13", "code128", "code128", "qr"]);
    expect(fits("ean8", "20001230")).toBe(true);
    expect(fits("ean8", "20001231")).toBe(false);
  });
  it("toont cijfers in groepjes", () => {
    expect(readable("2000001234563")).toBe("2 000001 234563");
    expect(readable("0000123456")).toBe("0000 1234 56");
    expect(readable("TEST-0001")).toBe("TEST-0001");
  });
});

const card = (title: string, more: Partial<Card> = {}): Card => ({
  id: title,
  kind: "card",
  title,
  data: { nummer: "000012345678", codetype: "code128" },
  folder_id: null,
  archived: false,
  source: null,
  created_at: "",
  updated_at: "",
  favorite: false,
  used_at: null,
  ...more,
});

describe("de lijst", () => {
  const cards = [card("Zomer"), card("Bakker", { used_at: "2027-01-01T10:00:00+00:00" }), card("Apotheek"), card("Café", { favorite: true }), card("Markt", { used_at: "2027-01-02T10:00:00+00:00" })];
  const names = (q = "") => Object.values(group(cards, q)).map((g: Card[]) => g.map((c) => c.title));
  it("favorieten, laatst gebruikt, de rest op naam", () => {
    expect(names()).toEqual([["Café"], ["Markt", "Bakker"], ["Apotheek", "Zomer"]]);
  });
  it("zoekt op naam zonder accenten en op nummer", () => {
    expect(names("cafe")).toEqual([["Café"], [], []]);
    expect(names("0000 1234").flat()).toHaveLength(5);
    expect(names("niets").flat()).toEqual([]);
  });
  it("een vaste kleur met leesbare letters", () => {
    expect(colorOf(card("Markt"))).toBe(colorOf(card("Markt")));
    expect(colorOf(card("Markt", { data: { nummer: "1", codetype: "qr", kleur: "#ffff00" } }))).toBe("#ffff00");
    expect([inkOn("#ffff00"), inkOn("#1d4ed8")]).toEqual(["#000000", "#ffffff"]);
  });
});

describe("de kaart bij een boodschappenlijst", () => {
  const cards = [card("Testmarkt Plus"), card("Testmarkt Noord"), card("De Bakker klantenkaart"), card("Plus")];
  it("op de naam van de winkel, als hele woorden", () => {
    expect(matchList(cards, "Testmarkt week 12")?.title).toBe("Testmarkt Plus");
    expect(matchList(cards, "testmarkt noord")?.title).toBe("Testmarkt Noord");
    expect(matchList(cards, "Zaterdag bij de bakker")?.title).toBe("De Bakker klantenkaart");
    expect(matchList(cards, "Boodschappen")).toBeNull();
    expect(matchList(cards, "Testmarkten")).toBeNull();
  });
  it("wat je zelf koos gaat voor; geen kaart kan ook", () => {
    const data = { items: cards, lists: { a: "Plus", b: "", c: "weg" } };
    expect(cardForList(data, "a", "Testmarkt")?.title).toBe("Plus");
    expect(cardForList(data, "b", "Testmarkt")).toBeNull();
    expect(cardForList(data, "c", "Testmarkt")?.title).toBe("Testmarkt Plus");
  });
});
