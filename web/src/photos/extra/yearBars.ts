// De staafjes per maand in het jaaroverzicht. Puur, zodat het te testen is.

import { bcp47 } from "../../i18n/locale";
import type { Count } from "./api";

export interface MonthBar {
  month: string;
  count: number;
  /** Hoogte als deel van de hoogste maand (0..1) */
  share: number;
  /** De hoogste maand (daar staat het getal boven) */
  peak: boolean;
  /** "jan", "feb", ... */
  short: string;
}

/** Alle twaalf maanden van het jaar, ook die zonder foto's. */
export function monthBars(year: number, months: readonly Count[], locale = bcp47()): MonthBar[] {
  const counts = new Map(months.map((m) => [m.key, m.count]));
  const fmt = new Intl.DateTimeFormat(locale, { month: "short", timeZone: "UTC" });
  const keys = Array.from({ length: 12 }, (_, i) => `${year}-${String(i + 1).padStart(2, "0")}`);
  const max = Math.max(0, ...keys.map((k) => counts.get(k) ?? 0));
  let peakDone = false;
  return keys.map((month, i) => {
    const count = counts.get(month) ?? 0;
    const peak = !peakDone && max > 0 && count === max;
    if (peak) peakDone = true;
    return {
      month,
      count,
      share: max ? count / max : 0,
      peak,
      short: fmt.format(new Date(Date.UTC(year, i, 1))).replace(".", ""),
    };
  });
}
