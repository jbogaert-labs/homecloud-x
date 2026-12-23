// The layout of the disk usage map (plugin schijfgebruik): a squarified treemap (Bruls, Huizing
// and Van Wijk), so blocks stay close to a square. Without React, so it can be tested.

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** A rectangle per value, in the same order, together filling `box`. Values must be sorted from
 * large to small; zero gives an empty rectangle. */
export function squarify(values: readonly number[], box: Rect): Rect[] {
  const out: Rect[] = [];
  const sum = values.reduce((a, b) => a + b, 0);
  let { x, y, w, h } = box;
  if (sum <= 0 || w <= 0 || h <= 0) return values.map(() => ({ x, y, w: 0, h: 0 }));
  const scale = (w * h) / sum;
  let i = 0;
  while (i < values.length) {
    const side = Math.min(w, h);
    let row = 0;
    let end = i;
    let worst = Infinity;
    // Add to the row as long as its least square block gets better
    while (end < values.length) {
      const area = values[end] * scale;
      const next = row + area;
      const thick = side > 0 ? next / side : 0;
      const ratio = (a: number) => (thick > 0 && a > 0 ? Math.max((thick * thick) / a, a / (thick * thick)) : Infinity);
      const now = Math.max(ratio(values[i] * scale), ratio(area));
      if (end > i && now > worst) break;
      worst = now;
      row = next;
      end++;
    }
    const thick = side > 0 ? row / side : 0;
    let along = 0;
    for (; i < end; i++) {
      const length = thick > 0 ? (values[i] * scale) / thick : 0;
      out.push(w >= h ? { x, y: y + along, w: thick, h: length } : { x: x + along, y, w: length, h: thick });
      along += length;
    }
    if (w >= h) {
      x += thick;
      w = Math.max(0, w - thick);
    } else {
      y += thick;
      h = Math.max(0, h - thick);
    }
  }
  return out;
}

export interface Usage {
  id?: string;
  name: string;
  kind: string;
  type?: string;
  size: number;
  versions?: number;
  files: number;
  children?: Usage[];
}

export const total = (u: Usage): number => u.size + (u.versions ?? 0);

/** What is too small to see goes together in one block: [shown, the size of the rest]. */
export function split<T extends Usage>(items: readonly T[], all: number, min = 0.004): [T[], number] {
  const shown = items.filter((u) => total(u) > 0 && total(u) >= all * min);
  return [shown, Math.max(0, all - shown.reduce((a, u) => a + total(u), 0))];
}
