import { describe, expect, it, vi } from "vitest";
import { accentFor, accentText, applyAccent, applyBackground, brandingUrl, contrast, loadBranding, MIN_CONTRAST, setBranding } from "./branding";

describe("huisstijl", () => {
  it("vraagt het één keer en valt terug op de standaard", async () => {
    const fetchFn = vi.fn(async () => new Response(JSON.stringify({ logo: "abc", background: null })));
    const a = await loadBranding(fetchFn as unknown as typeof fetch);
    const b = await loadBranding(fetchFn as unknown as typeof fetch);
    expect(a).toEqual({ logo: "abc", background: null, accent: null });
    expect(b).toBe(a);
    expect(fetchFn).toHaveBeenCalledTimes(1);
    setBranding({ logo: null, background: "x" });
    expect(brandingUrl("background", "x y")).toBe("/api/v1/branding/background?v=x%20y");
  });
});

describe("de achtergrond op elke pagina", () => {
  it("een klasse en het adres op <html>, en weer weg", () => {
    const props = new Map<string, string>();
    const classes = new Set<string>();
    const root = {
      style: {
        setProperty: (k: string, v: string) => props.set(k, v),
        removeProperty: (k: string) => props.delete(k),
        getPropertyValue: (k: string) => props.get(k) ?? "",
      },
      classList: {
        add: (c: string) => classes.add(c),
        remove: (c: string) => classes.delete(c),
        contains: (c: string) => classes.has(c),
      },
    } as unknown as HTMLElement;
    applyBackground("v1", root);
    expect(root.classList.contains("brand-bg")).toBe(true);
    expect(root.style.getPropertyValue("--brand-bg")).toBe('url("/api/v1/branding/background?v=v1")');
    applyAccent("#a0144b", root);
    // Licht: al leesbaar, dus ongewijzigd; donker: lichter gemaakt
    expect(root.style.getPropertyValue("--brand-accent-l")).toBe("#a0144b");
    expect(root.style.getPropertyValue("--brand-accent-l-fg")).toBe("#ffffff");
    expect(root.style.getPropertyValue("--brand-accent-d")).not.toBe("#a0144b");
    applyAccent("url(x)", root);
    expect(root.style.getPropertyValue("--brand-accent-l")).toBe("");
    expect(root.style.getPropertyValue("--brand-accent-d")).toBe("");
    applyBackground(null, root);
    expect(root.classList.contains("brand-bg")).toBe(false);
    expect(root.style.getPropertyValue("--brand-bg")).toBe("");
  });
});

describe("de achtergrond uitzetten", () => {
  it("uit is zoals zonder achtergrond, de foto blijft bekend", () => {
    const classes = new Set<string>();
    const root = {
      style: { setProperty: () => {}, removeProperty: () => {} },
      classList: { add: (c: string) => classes.add(c), remove: (c: string) => classes.delete(c) },
    };
    vi.stubGlobal("document", { documentElement: root });
    try {
      setBranding({ logo: null, background: "v1", background_on: false });
      expect(classes.has("brand-bg")).toBe(false);
      setBranding({ logo: null, background: "v1", background_on: true });
      expect(classes.has("brand-bg")).toBe(true);
      // Een oudere server zonder het veld: aan
      setBranding({ logo: null, background: "v1", background_on: false });
      setBranding({ logo: null, background: "v1" });
      expect(classes.has("brand-bg")).toBe(true);
      setBranding({ logo: null, background: null });
      expect(classes.has("brand-bg")).toBe(false);
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("de accentkleur per thema", () => {
  const PAGES = { l: ["#ffffff", "#f5f5f4"], d: ["#121212", "#1e1e1e"] } as const;
  const SAMPLES = ["#1d5fd1", "#a0144b", "#ffd400", "#00ff00", "#000000", "#ffffff", "#777777", "#e0457b", "#0b1220", "#7aa7ff"];

  it("links en randen halen minstens 4,5:1 in licht en donker", () => {
    for (const hex of SAMPLES) {
      for (const theme of ["l", "d"] as const) {
        const p = accentFor(hex, theme);
        for (const bg of PAGES[theme]) expect(contrast(p.accent, bg), `${hex} ${theme} op ${bg}`).toBeGreaterThanOrEqual(MIN_CONTRAST);
        expect(contrast(p.selectedFg, p.selected), `${hex} ${theme} selectie`).toBeGreaterThanOrEqual(MIN_CONTRAST);
        expect(contrast(p.accentFg, p.accent), `${hex} ${theme} knop`).toBeGreaterThanOrEqual(MIN_CONTRAST);
      }
    }
  });

  it("een kleur die al leesbaar is, blijft gelijk", () => {
    expect(accentFor("#1d5fd1", "l").accent).toBe("#1d5fd1");
    expect(accentFor("#7aa7ff", "d").accent).toBe("#7aa7ff");
    expect(accentFor("#A0144B", "l").accent).toBe("#a0144b");
  });

  it("schuift alleen zo ver als nodig", () => {
    const light = accentFor("#ffd400", "l").accent;
    expect(contrast(light, "#f5f5f4")).toBeLessThan(MIN_CONTRAST + 0.3);
    const dark = accentFor("#a0144b", "d").accent;
    expect(contrast(dark, "#1e1e1e")).toBeLessThan(MIN_CONTRAST + 0.3);
  });
});

describe("tekst op de accentkleur", () => {
  it("wit op donker, zwart op licht", () => {
    expect(accentText("#1d5fd1")).toBe("#ffffff");
    expect(accentText("#ffd400")).toBe("#1a1a1a");
    expect(accentText("#000000")).toBe("#ffffff");
  });
});
