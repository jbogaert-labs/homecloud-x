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

export interface Block {
  item: Usage;
  /** The folders it lies in on the map, the outermost first */
  trail: Usage[];
  rect: Rect;
  /** A folder that shows what is in it as blocks of its own */
  open: boolean;
  /** The height of the strip with its name, 0 without one */
  head: number;
}

/** The least a block needs on screen, in square pixels: at the top (below it, it goes to "the
 * rest") and inside a folder (below it, it is left out) */
const TOP_AREA = 700;
const INNER_AREA = 12;
const HEAD = 20;
const BLOCKS = 4000;

/**
 * Every block of the map. The items fill `box` together with `rest`, what they leave of the
 * whole; a folder that is large enough on screen shows what is in it as blocks inside its own,
 * and so on, as deep as its children go. Parents come before what is in them, so drawing in this
 * order puts the inner blocks on top.
 */
export function layout(items: readonly Usage[], rest: number, box: Rect): { blocks: Block[]; rest: Rect | null } {
  const blocks: Block[] = [];
  const area = box.w * box.h;
  const all = items.reduce((a, u) => a + total(u), Math.max(0, rest));
  if (area <= 0 || all <= 0) return { blocks, rest: null };
  const [shown, small] = split(items, all, Math.max(0.001, TOP_AREA / area));
  const rects = squarify([...shown.map(total), small], box);

  const fill = (u: Usage, r: Rect, trail: Usage[]): void => {
    const top = trail.length === 0;
    const open = !!u.children?.length && (top ? r.w > 60 && r.h > 60 : r.w > 12 && r.h > 12);
    const head = top && r.h > 46 ? HEAD : 0;
    blocks.push({ item: u, trail, rect: r, open, head });
    if (!open || blocks.length >= BLOCKS) return;
    const pad = top ? 3 : 1;
    const inner = {
      x: r.x + pad,
      y: r.y + (head || pad),
      w: r.w - 2 * pad,
      h: r.h - (head || pad) - pad,
    };
    const room = inner.w * inner.h;
    if (room <= 0) return;
    // What is in the folder but not on the map stays empty: the folder shows through there
    const [fit, left] = split(u.children ?? [], total(u), INNER_AREA / room);
    const places = squarify([...fit.map(total), left], inner);
    const path = [...trail, u];
    fit.forEach((c, i) => {
      if (places[i].w >= 2 && places[i].h >= 2) fill(c, places[i], path);
    });
  };

  shown.forEach((u, i) => {
    fill(u, rects[i], []);
  });
  const last = rects[shown.length];
  return { blocks, rest: small > 0 && last.w > 2 && last.h > 2 ? last : null };
}
