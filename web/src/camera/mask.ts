// The grid of the motion masks: 16 × 9 cells over the picture, numbered from the top left (as in
// the recorder). Pure functions, tested in extra.test.ts.

export const MASK_COLS = 16;
export const MASK_ROWS = 9;

/** The cell at this place (0..1 from the left and the top), or null outside the picture. */
export function cellAt(x: number, y: number): number | null {
  if (!(x >= 0 && x < 1 && y >= 0 && y < 1)) return null;
  return Math.floor(y * MASK_ROWS) * MASK_COLS + Math.floor(x * MASK_COLS);
}

/** With or without this cell, in order; the same array when nothing changes. */
export function withCell(cells: number[], cell: number, on: boolean): number[] {
  if (cells.includes(cell) === on) return cells;
  return on ? [...cells, cell].sort((a, b) => a - b) : cells.filter((c) => c !== cell);
}

/** The cell an arrow key goes to (it stops at the edge), or null for another key. */
export function moved(cell: number, key: string): number | null {
  const row = Math.floor(cell / MASK_COLS);
  const col = cell % MASK_COLS;
  if (key === "ArrowLeft") return col > 0 ? cell - 1 : cell;
  if (key === "ArrowRight") return col < MASK_COLS - 1 ? cell + 1 : cell;
  if (key === "ArrowUp") return row > 0 ? cell - MASK_COLS : cell;
  if (key === "ArrowDown") return row < MASK_ROWS - 1 ? cell + MASK_COLS : cell;
  return null;
}
