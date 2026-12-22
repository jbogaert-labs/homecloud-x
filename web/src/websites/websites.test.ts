import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas } from "../i18n";
import { errorKey, factsText, headersText, hostOf, parseAmount, parseHeaders, safeUrl } from "./util";

describe("websites", () => {
  beforeAll(() => loadAreas(["websites"]));

  it("geeft de tekst bij een fout van de server", () => {
    expect(errorKey("status_404")).toBe("websites.err.status");
    expect(errorKey("filter_empty")).toBe("websites.err.filter_empty");
    expect(errorKey("step_2")).toBe("websites.err.step");
    expect(errorKey("iets_nieuws")).toBe("websites.err.unknown");
  });
  it("opent alleen http(s)", () => {
    expect(safeUrl("https://a.be/x")).toBe("https://a.be/x");
    expect(safeUrl("javascript:alert(1)")).toBeNull();
    expect(hostOf("https://www.a.be/x?y")).toBe("www.a.be");
  });
  it("toont de prijs en de voorraad", () => {
    const f = { name: "Lamp", price: 12.5, currency: "EUR", stock: true };
    expect(factsText(f).replace(/\s/g, " ")).toBe("€ 12,50 · op voorraad");
    expect(factsText({ ...f, currency: "", stock: null })).toBe("12,5");
    expect(factsText({ ...f, price: null, stock: false })).toBe("niet op voorraad");
  });
  it("leest kopteksten en bedragen", () => {
    const text = "Cookie: a=1; b=2\nX-A: http://x";
    expect(parseHeaders(`${text}\n\n`)).toEqual({ Cookie: "a=1; b=2", "X-A": "http://x" });
    expect(headersText(parseHeaders(text) ?? {})).toBe(text);
    expect(parseHeaders("geen waarde")).toBeNull();
    expect([parseAmount(" 12,5 "), parseAmount("7"), parseAmount(""), parseAmount("ca. 5")]).toEqual([
      12.5,
      7,
      null,
      undefined,
    ]);
  });
});
