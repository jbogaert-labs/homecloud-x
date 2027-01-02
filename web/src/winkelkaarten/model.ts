// Winkelkaarten: de gegevens van een kaart, de volgorde van de lijst en welke kaart bij een
// boodschappenlijst hoort. Puur, zonder React.

import type { Item } from "../thuis/api";
import type { Code } from "./codes";

export interface CardData {
  nummer: string;
  codetype: Code;
  kaartnummer?: string;
  kleur?: string;
  notities?: string;
  foto?: string;
}

export type Card = Omit<Item, "data" | "summary" | "next"> & {
  data: CardData & Record<string, unknown>;
  favorite: boolean;
  used_at: string | null;
};

export interface Cards {
  items: Card[];
  /** Boodschappenlijst → kaart; "" = bewust geen kaart */
  lists: Record<string, string>;
}

export const API = "/api/v1/thuis/winkelkaarten";
export const COLORS = ["#1d4ed8", "#0e7490", "#15803d", "#a16207", "#c2410c", "#b91c1c", "#be185d", "#7e22ce", "#334155"] as const;

/** Zonder gekozen kleur: altijd dezelfde bij dezelfde naam. */
export function colorOf(card: { title: string; data: { kleur?: string } }): string {
  if (card.data.kleur) return card.data.kleur;
  let h = 0;
  for (const c of card.title) h = (h * 31 + c.codePointAt(0)!) >>> 0;
  return COLORS[h % COLORS.length];
}

/** Zwarte of witte letters op deze kleur (het hoogste contrast, WCAG). */
export function inkOn(color: string): "#000000" | "#ffffff" {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const v = Number.parseInt(color.slice(i, i + 2), 16) / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  const l = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  return 1.05 / (l + 0.05) >= (l + 0.05) / 0.05 ? "#ffffff" : "#000000";
}

/** Kleine letters, zonder accenten en leestekens. */
export function fold(s: string): string {
  return s
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();
}

export interface Groups {
  favorites: Card[];
  recent: Card[];
  rest: Card[];
}

const RECENT = 4;

/** Favorieten, de laatst gebruikte en de rest op naam. Met een zoekopdracht alleen wat past. */
export function group(cards: readonly Card[], query = ""): Groups {
  const q = fold(query);
  const digits = query.replace(/[\s-]/g, "");
  const found = cards.filter((c) => !q || fold(c.title).includes(q) || fold(c.data.notities ?? "").includes(q) || (digits.length > 2 && `${c.data.nummer} ${c.data.kaartnummer ?? ""}`.includes(digits)));
  const byName = (a: Card, b: Card) => a.title.localeCompare(b.title, undefined, { sensitivity: "base" });
  const favorites = found.filter((c) => c.favorite).sort(byName);
  const recent = found
    .filter((c) => !c.favorite && c.used_at)
    .sort((a, b) => b.used_at!.localeCompare(a.used_at!))
    .slice(0, RECENT);
  const shown = new Set([...favorites, ...recent]);
  return { favorites, recent, rest: found.filter((c) => !shown.has(c)).sort(byName) };
}

// Woorden in de naam van een kaart die niets over de winkel zeggen
const FILLER = new Set(["kaart", "klantenkaart", "winkelkaart", "spaarkaart", "voordeelkaart", "card", "loyalty", "club", "bonus", "plus", "extra", "de", "het", "mijn", "my", "the"]);

function words(s: string): string[] {
  const all = fold(s).split(" ").filter(Boolean);
  const real = all.filter((w) => !FILLER.has(w));
  return real.length ? real : all;
}

/** De kaart van de winkel in de naam van de lijst ("Testmarkt week 12" → kaart "Testmarkt Plus"):
 * alle woorden van de kaart staan als hele woorden na elkaar in de naam van de lijst. De langste
 * naam wint, dan een favoriet, dan de laatst gebruikte. */
export function matchList(cards: readonly Card[], listName: string): Card | null {
  const list = ` ${words(listName).join(" ")} `;
  const hits = cards
    .map((card) => ({ card, key: words(card.title).join(" ") }))
    .filter(({ key }) => key.length > 1 && list.includes(` ${key} `))
    .sort(
      (a, b) =>
        b.key.length - a.key.length || Number(b.card.favorite) - Number(a.card.favorite) || (b.card.used_at ?? "").localeCompare(a.card.used_at ?? ""),
    );
  return hits[0]?.card ?? null;
}

/** De kaart bij een lijst: wat je zelf koos, anders op naam. */
export function cardForList(data: Cards, listId: string, listName: string): Card | null {
  const chosen = data.lists[listId];
  if (chosen === "") return null;
  return data.items.find((c) => c.id === chosen) ?? matchList(data.items, listName);
}
