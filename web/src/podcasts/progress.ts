// Waar je stopte (plugin podcasts): wanneer de speler zijn plek naar de server stuurt, en wat er
// over een aflevering te zeggen valt. Puur, getest in progress.test.ts.

/** Om de zoveel seconden afspelen de plek bewaren (en ook bij pauze, sluiten en het einde). */
export const SAVE_EVERY_S = 15;

/** Moet de plek nu naar de server? Alleen als hij echt veranderde (5 s of meer). */
export function shouldSave(position: number, lastSaved: number | null, playing: boolean, elapsed: number): boolean {
  if (lastSaved !== null && Math.abs(position - lastSaved) < 5) return false;
  return !playing || elapsed >= SAVE_EVERY_S;
}

/** Waar de speler begint: de bewaarde plek, behalve vlak voor het einde (dan vooraan). */
export function startAt(position: number, duration: number | null): number {
  if (position <= 0) return 0;
  if (duration && position >= duration - 10) return 0;
  return position;
}

/** Hoeveel er nog over is, in seconden (null als de duur onbekend is). */
export function remaining(position: number, duration: number | null): number | null {
  if (!duration || duration <= 0) return null;
  return Math.max(0, Math.round(duration - position));
}

/** Het aandeel dat al gehoord is (0-1), voor de balk onder een aflevering. */
export function fraction(position: number, duration: number | null, played: boolean): number {
  if (played) return 1;
  if (!duration || duration <= 0 || position <= 0) return 0;
  return Math.min(1, position / duration);
}

export const SPEEDS = [0.8, 1, 1.2, 1.5, 1.75, 2] as const;

/** De volgende snelheid in de rij (na de laatste weer de eerste). */
export function nextSpeed(current: number): number {
  const i = SPEEDS.findIndex((s) => Math.abs(s - current) < 0.01);
  return SPEEDS[(i + 1) % SPEEDS.length];
}
