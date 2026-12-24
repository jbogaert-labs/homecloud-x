// Huisstijl (zoals bij Nextcloud): een eigen logo en achtergrond die een beheerder instelt in
// /beheer. De API staat in api/app/routers/branding.py; GET /api/v1/branding is openbaar, want
// het inlogscherm heeft het nodig. Eén verzoek per sessie; na een wijziging in /beheer opnieuw.
import { useEffect, useState } from "react";
import { applyInstallLocale } from "./i18n/locale";

export type BrandingKind = "logo" | "background";

export interface Branding {
  logo: string | null;
  background: string | null;
  /** "#rrggbb", of null voor het standaardblauw */
  accent?: string | null;
  /** De standaardtaal van deze installatie (null: de taal van de browser) */
  locale?: string | null;
  /** Of die taal in Beheer gekozen is (anders PLATFORM_DEFAULT_LOCALE of niets) */
  locale_set?: boolean;
  /** Of de achtergrond getoond wordt (false: zoals zonder achtergrond, de foto blijft bewaard) */
  background_on?: boolean;
}

const NONE: Branding = { logo: null, background: null, accent: null };
let current: Branding = NONE;
let loading: Promise<Branding> | null = null;
const listeners = new Set<(b: Branding) => void>();

/** Het adres van de afbeelding; met v voor altijd in de cache. */
export function brandingUrl(kind: BrandingKind, v: string): string {
  return `/api/v1/branding/${kind}?v=${encodeURIComponent(v)}`;
}

export function setBranding(b: Branding): void {
  current = { logo: b.logo ?? null, background: b.background ?? null, accent: b.accent ?? null };
  // Een oudere server kent het veld niet: dan staat de achtergrond aan
  if (b.background_on === false) current.background_on = false;
  applyBackground(current.background_on === false ? null : current.background);
  applyAccent(current.accent ?? null);
  for (const l of listeners) l(current);
}

/** De achtergrond op elke pagina (zoals bij Nextcloud): een klasse op <html> en het adres in
 * --brand-bg; base.css legt hem schermvullend achter alles en de pagina's op een paneel. */
export function applyBackground(v: string | null, root: HTMLElement | undefined = globalThis.document?.documentElement): void {
  if (!root) return;
  if (v) {
    root.style.setProperty("--brand-bg", `url("${brandingUrl("background", v)}")`);
    root.classList.add("brand-bg");
  } else {
    root.style.removeProperty("--brand-bg");
    root.classList.remove("brand-bg");
  }
}

export function loadBranding(fetchFn: typeof fetch = fetch): Promise<Branding> {
  loading ??= fetchFn("/api/v1/branding", { credentials: "same-origin" })
    .then((r) => (r.ok ? (r.json() as Promise<Branding>) : NONE))
    .catch(() => NONE)
    .then((b) => {
      setBranding(b);
      // Alleen als de server het veld kent (een oudere server zegt niets: niets veranderen)
      if ("locale" in b) applyInstallLocale(b.locale);
      return current;
    });
  return loading;
}

/** De huisstijl in een component; eerst leeg (de standaard), daarna wat de server zegt. */
export function useBranding(): Branding {
  const [b, setB] = useState<Branding>(current);
  useEffect(() => {
    listeners.add(setB);
    void loadBranding();
    return () => {
      listeners.delete(setB);
    };
  }, []);
  return b;
}

// De accentkleur per thema: tokens.css leest --brand-accent-l (licht) en --brand-accent-d (donker),
// met het standaardblauw als terugval. Zo volgt de kleur het thema (ook "het systeem volgen")
// zonder script, en blijft alles zoals het was zolang er geen eigen kleur is.
const ACCENT_VARS = [
  "--brand-accent-l",
  "--brand-accent-l-fg",
  "--brand-selected-l",
  "--brand-selected-l-fg",
  "--brand-accent-d",
  "--brand-accent-d-fg",
  "--brand-selected-d",
  "--brand-selected-d-fg",
];

/** Dezelfde waarden als tokens.css: --bg, --surface en --fg per thema. */
const THEMES = {
  l: { bg: "#ffffff", surface: "#f5f5f4", fg: "#1a1a1a" },
  d: { bg: "#121212", surface: "#1e1e1e", fg: "#ececec" },
} as const;

/** Links en randen in de accentkleur: minstens 4,5:1 (WCAG AA voor gewone tekst). */
export const MIN_CONTRAST = 4.5;

type Rgb = [number, number, number];

function rgb(hex: string): Rgb {
  return [1, 3, 5].map((i) => Number.parseInt(hex.slice(i, i + 2), 16)) as Rgb;
}

function hexOf(c: Rgb): string {
  return `#${c.map((v) => Math.round(Math.min(255, Math.max(0, v))).toString(16).padStart(2, "0")).join("")}`;
}

/** Relatieve luminantie volgens WCAG 2. */
export function luminance(hex: string): number {
  const [r, g, b] = rgb(hex).map((v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** Het contrast tussen twee kleuren (1 tot 21). */
export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

/** a en b gemengd: t = 0 is a, t = 1 is b. */
function mix(a: string, b: string, t: number): string {
  const ca = rgb(a);
  const cb = rgb(b);
  return hexOf([0, 1, 2].map((i) => ca[i] + (cb[i] - ca[i]) * t) as Rgb);
}

/** De kleur zo weinig mogelijk naar `toward` schuiven (zwart of wit) tot ze op elke achtergrond
 * minstens `min` contrast heeft. De tint blijft, alleen licht of donker verandert. */
function readable(hex: string, backgrounds: readonly string[], toward: string, min = MIN_CONTRAST): string {
  const ok = (c: string) => backgrounds.every((bg) => contrast(c, bg) >= min);
  if (ok(hex)) return hex;
  for (let step = 1; step <= 100; step++) {
    const c = mix(hex, toward, step / 100);
    if (ok(c)) return c;
  }
  return toward;
}

export interface AccentPalette {
  accent: string;
  accentFg: string;
  selected: string;
  selectedFg: string;
}

/** De accentkleur voor het lichte (l) of donkere (d) thema: zo nodig donkerder of lichter, zodat
 * links en randen leesbaar blijven op de pagina en op panelen. */
export function accentFor(hex: string, theme: "l" | "d"): AccentPalette {
  const t = THEMES[theme];
  const toward = theme === "l" ? "#000000" : "#ffffff";
  const accent = readable(hex.toLowerCase(), [t.bg, t.surface], toward);
  // De selectie: een zachte tint van de kleur, met tekst die er goed op leesbaar is
  const selected = mix(t.bg, accent, 0.22);
  const selectedFg = readable(mix(t.fg, accent, 0.45), [selected], t.fg);
  return { accent, accentFg: accentText(accent), selected, selectedFg };
}

/** Tekst op de accentkleur: zwart op een lichte kleur, wit op een donkere (WCAG-luminantie). */
export function accentText(hex: string): string {
  // Het punt waar zwart en wit even veel contrast geven
  return luminance(hex) > 0.179 ? "#1a1a1a" : "#ffffff";
}

/** De accentkleur (huisstijl): knoppen, links, focus en de selectie, per thema bijgestuurd. */
export function applyAccent(hex: string | null, root: HTMLElement | undefined = globalThis.document?.documentElement): void {
  if (!root) return;
  if (!hex || !/^#[0-9a-f]{6}$/i.test(hex)) {
    for (const v of ACCENT_VARS) root.style.removeProperty(v);
    return;
  }
  for (const theme of ["l", "d"] as const) {
    const p = accentFor(hex, theme);
    root.style.setProperty(`--brand-accent-${theme}`, p.accent);
    root.style.setProperty(`--brand-accent-${theme}-fg`, p.accentFg);
    root.style.setProperty(`--brand-selected-${theme}`, p.selected);
    root.style.setProperty(`--brand-selected-${theme}-fg`, p.selectedFg);
  }
}
