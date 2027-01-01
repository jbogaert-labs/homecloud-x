// Winkelkaarten (plugin thuis-winkelkaarten, docs/winkelkaarten.md): de codetypes en welk nummer
// erin past. Dezelfde regels als de server (api/app/thuis/kaarten.py) en de Android-app
// (kaarten/Codes.kt); codes.fixture.json is voor alle drie de lijst met gevallen.

export const CODES = ["ean13", "ean8", "code128", "code39", "itf", "qr", "aztec", "pdf417", "datamatrix"] as const;
export type Code = (typeof CODES)[number];

export const CODE_NAMES: Record<Code, string> = {
  ean13: "EAN-13",
  ean8: "EAN-8",
  code128: "Code 128",
  code39: "Code 39",
  itf: "ITF",
  qr: "QR",
  aztec: "Aztec",
  pdf417: "PDF417",
  datamatrix: "Data Matrix",
};

const MAX_1D = 80;
const MAX_2D = 1000;

/** code: de foutcode van de server (i18n/errors/thuis.ts) */
export class CardCodeError extends Error {
  constructor(public code: string) {
    super(code);
  }
}

export function isCode(value: unknown): value is Code {
  return (CODES as readonly unknown[]).includes(value);
}

function eanCheck(digits: string): number {
  let sum = 0;
  for (let k = 0; k < digits.length; k++) sum += Number(digits[digits.length - 1 - k]) * (k % 2 === 0 ? 3 : 1);
  return (10 - (sum % 10)) % 10;
}

function validEan(s: string, length: number): boolean {
  return s.length === length && /^[0-9]+$/.test(s) && eanCheck(s.slice(0, -1)) === Number(s.at(-1));
}

/** Het nummer zoals het in de code staat; CardCodeError als het niet past. Een UPC-A (12 cijfers)
 * is een EAN-13 met een 0 ervoor: dezelfde streepjes. */
export function normal(code: string, number: string): string {
  const bad = (reason: string) => new CardCodeError(`kaart_${reason}`);
  if (!isCode(code)) throw bad("type");
  if (code === "ean13" || code === "ean8" || code === "itf") {
    let s = number.replace(/[\s-]/g, "");
    if (code === "ean13" && validEan(s, 12)) s = `0${s}`;
    if (!/^[0-9]+$/.test(s)) throw bad("cijfers");
    if (code === "itf") {
      if (s.length % 2 || s.length < 6 || s.length > MAX_1D) throw bad("itf");
      return s;
    }
    const length = code === "ean13" ? 13 : 8;
    if (s.length !== length) throw bad("lengte");
    if (!validEan(s, length)) throw bad("controle");
    return s;
  }
  if (code === "code39" || code === "code128") {
    const s = number.trim();
    if (!s) throw bad("leeg");
    if (s.length > MAX_1D) throw bad("lang");
    if (!(code === "code39" ? /^[0-9A-Z .$/+%-]+$/ : /^[ -~]+$/).test(s)) throw bad("tekens");
    return s;
  }
  if (!number.trim()) throw bad("leeg");
  if ([...number].length > MAX_2D) throw bad("lang");
  if (number.includes("\0") || /[\ud800-\udfff]/u.test(number)) throw bad("tekens");
  return number;
}

export function fits(code: string, number: string): boolean {
  try {
    normal(code, number);
    return true;
  } catch {
    return false;
  }
}

/** Een eerste gok van het type bij een getypt nummer. Alleen een gok: de cijfers zeggen niet
 * zeker welk type het is, daarom staat de keuze erbij in het formulier. */
export function guess(number: string): Code {
  const s = number.replace(/[\s-]/g, "");
  if (validEan(s, 13) || validEan(s, 12)) return "ean13";
  if (validEan(s, 8)) return "ean8";
  return /^[ -~]*$/.test(number) && number.trim().length <= MAX_1D ? "code128" : "qr";
}

/** Het nummer om te lezen en voor te lezen: cijfers in groepjes. */
export function readable(number: string): string {
  const s = number.trim();
  if (/^[0-9]{13}$/.test(s)) return `${s[0]} ${s.slice(1, 7)} ${s.slice(7)}`;
  if (/^[0-9]{9,}$/.test(s)) return s.replace(/([0-9]{4})(?=[0-9])/g, "$1 ");
  return s;
}
