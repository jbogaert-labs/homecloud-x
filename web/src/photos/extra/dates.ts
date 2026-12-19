// Rekenen met de opnamedatum voor "Datum aanpassen" (photos/extra). Puur, zodat het te testen is.

/** Zo ver mag je hooguit verschuiven (de server: 100 jaar, in minuten). */
export const MAX_SHIFT = 100 * 366 * 24 * 60;

function whole(v: string): number {
  const n = Math.trunc(Number(v));
  return Number.isFinite(n) && n > 0 ? n : 0;
}

/** De verschuiving in minuten (negatief: vroeger); 0 als er niets ingevuld is. Hooguit MAX_SHIFT. */
export function shiftMinutes(days: string, hours: string, minutes: string, later: boolean): number {
  const total = Math.min(MAX_SHIFT, whole(days) * 1440 + whole(hours) * 60 + whole(minutes));
  return total === 0 ? 0 : later ? total : -total;
}

/** Een opnamedatum van de server ("2024-06-01T12:30:00Z", de kloktijd als UTC) voor een veld
 * datetime-local: "2024-06-01T12:30" (met seconden als die er zijn). */
export function toLocalInput(takenAt: string | null): string {
  if (!takenAt) return "";
  const m = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(:\d{2})?/.exec(takenAt);
  if (!m) return "";
  return m[3] && m[3] !== ":00" ? `${m[1]}T${m[2]}${m[3]}` : `${m[1]}T${m[2]}`;
}

/** Wat een veld datetime-local geeft, voor de server (altijd met seconden). */
export function fromLocalInput(v: string): string {
  return v.length === 16 ? `${v}:00` : v;
}
