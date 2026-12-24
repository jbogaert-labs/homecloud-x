// Kleine hulpjes van de pagina Websites volgen (plugin websites), los te testen.

import { fmt, type MessageKey, t } from "../i18n";

export interface DiffLine {
  t: "same" | "add" | "del" | "skip";
  text: string;
}

/** De keuzes voor "Controleren om de" (minuten). */
export const INTERVALS = [5, 15, 30, 60, 180, 360, 720, 1440, 10080];

export function intervalLabel(min: number): string {
  if (min % 10080 === 0) return t("websites.every.weeks", { n: min / 10080 });
  if (min % 1440 === 0) return t("websites.every.days", { n: min / 1440 });
  if (min % 60 === 0) return t("websites.every.hours", { n: min / 60 });
  return t("websites.every.minutes", { n: min });
}

export interface Facts {
  name: string;
  price: number | null;
  currency: string;
  stock: boolean | null;
}

/** "€ 12,50 · op voorraad" in de taal van de gebruiker. */
export function factsText(f: Facts): string {
  const parts: string[] = [];
  if (f.price !== null) {
    parts.push(
      /^[A-Z]{3}$/.test(f.currency)
        ? fmt.number(f.price, { style: "currency", currency: f.currency })
        : `${fmt.number(f.price)} ${f.currency}`.trim(),
    );
  }
  if (f.stock !== null) parts.push(t(f.stock ? "websites.inStock" : "websites.outOfStock"));
  return parts.join(" · ");
}

export type StepKind = "click" | "type" | "wait" | "scroll";
export interface Step {
  do: StepKind;
  selector: string;
  text: string;
}
export const STEPS: StepKind[] = ["click", "type", "wait", "scroll"];

/** De kopteksten als regels "naam: waarde", en terug. null: een regel zonder dubbele punt. */
export function headersText(headers: Record<string, string>): string {
  return Object.entries(headers)
    .map(([k, v]) => `${k}: ${v}`)
    .join("\n");
}
export function parseHeaders(text: string): Record<string, string> | null {
  const out: Record<string, string> = {};
  for (const line of text.split("\n")) {
    if (!line.trim()) continue;
    const at = line.indexOf(":");
    if (at < 1) return null;
    out[line.slice(0, at).trim()] = line.slice(at + 1).trim();
  }
  return out;
}

/** Een bedrag zoals je het typt: "12,5" of "12.5"; leeg is null, onzin undefined. */
export function parseAmount(text: string): number | null | undefined {
  const clean = text.trim();
  if (!clean) return null;
  return /^-?\d+([.,]\d+)?$/.test(clean) ? Number(clean.replace(",", ".")) : undefined;
}

const ERRORS = [
  "unreachable",
  "too_big",
  "private",
  "kind",
  "filter_empty",
  "parse",
  "too_slow",
  "no_product",
  "browser_missing",
  "browser_down",
  "browser_token",
] as const;

/** De tekst bij last_error van de server ("status_404" → "De website antwoordt met 404"). */
export function errorKey(code: string): MessageKey {
  if (code.startsWith("status_")) return "websites.err.status";
  if (code.startsWith("step_")) return "websites.err.step";
  return (ERRORS as readonly string[]).includes(code) ? (`websites.err.${code}` as MessageKey) : "websites.err.unknown";
}

/** errorKey met het nummer ingevuld (status_404, step_2). */
export function errorOf(code: string): string {
  return t(errorKey(code), { n: code.split("_")[1] ?? "" });
}

/** Alleen http(s) als link (geen javascript:). */
export function safeUrl(url: string): string | null {
  return /^https?:\/\//i.test(url) ? url : null;
}

export function hostOf(url: string): string {
  try {
    return new URL(url).host || url;
  } catch {
    return url;
  }
}
