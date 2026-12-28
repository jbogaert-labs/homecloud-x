// The start screen of Workouts: which blocks someone sees, and in which order. The profile
// keeps the list (home); an empty list is the default.

export const HOME_BLOCKS = ["numbers", "goal", "weeks", "start", "recent", "weight", "measures"] as const;
export type HomeBlock = (typeof HOME_BLOCKS)[number];
export const HOME_DEFAULT: readonly HomeBlock[] = ["numbers", "weeks", "start", "recent"];

function known(b: string): b is HomeBlock {
  return (HOME_BLOCKS as readonly string[]).includes(b);
}

/** The blocks to show: the saved ones that still exist, each once; the default when none is left. */
export function homeBlocks(saved: readonly string[] | undefined): HomeBlock[] {
  const out = [...new Set((saved ?? []).filter(known))];
  return out.length ? out : [...HOME_DEFAULT];
}

/** Every block for the editor: the shown ones first in their order, then the hidden ones. */
export function homeChoices(saved: readonly string[] | undefined): { id: HomeBlock; on: boolean }[] {
  const on = homeBlocks(saved);
  return [...on.map((id) => ({ id, on: true })), ...HOME_BLOCKS.filter((b) => !on.includes(b)).map((id) => ({ id, on: false }))];
}

/** A block one place up (-1) or down (1). */
export function moved<T>(list: readonly T[], index: number, delta: -1 | 1): T[] {
  const out = [...list];
  const other = index + delta;
  const a = out[index];
  const b = out[other];
  if (a === undefined || b === undefined) return out;
  out[index] = b;
  out[other] = a;
  return out;
}
