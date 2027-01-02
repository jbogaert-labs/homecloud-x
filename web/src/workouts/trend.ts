// The numbers behind the weight chart: the average of the last days, the moving average and
// the trend (a straight line through the weigh-ins, read as a change per week).

export interface Point {
  /** ms since 1970 */
  x: number;
  y: number;
}

export const DAY_MS = 86_400_000;

/** The average of the values in the `days` days up to and including `until`, or null when
 * there is none. */
export function average(points: readonly Point[], until: number, days: number): number | null {
  const from = until - days * DAY_MS;
  let sum = 0;
  let n = 0;
  for (const p of points) {
    if (p.x > from && p.x <= until) {
      sum += p.y;
      n++;
    }
  }
  return n ? sum / n : null;
}

/** The moving average: at every point the average of the `days` days up to it. The points are
 * in the order of time. */
export function moving(points: readonly Point[], days: number): Point[] {
  const out: Point[] = [];
  let from = 0;
  let sum = 0;
  points.forEach((p, i) => {
    sum += p.y;
    for (let first = points[from]; first && first.x <= p.x - days * DAY_MS; first = points[from]) {
      sum -= first.y;
      from++;
    }
    out.push({ x: p.x, y: sum / (i - from + 1) });
  });
  return out;
}

export interface Trend {
  /** The change per day. */
  perDay: number;
  /** The value of the line at a moment. */
  at(x: number): number;
}

/** The straight line that fits the points best (least squares), or null when there are fewer
 * than two moments. */
export function trend(points: readonly Point[]): Trend | null {
  const n = points.length;
  if (n < 2) return null;
  const mx = points.reduce((s, p) => s + p.x, 0) / n;
  const my = points.reduce((s, p) => s + p.y, 0) / n;
  let sxx = 0;
  let sxy = 0;
  for (const p of points) {
    const dx = (p.x - mx) / DAY_MS;
    sxx += dx * dx;
    sxy += dx * (p.y - my);
  }
  if (sxx === 0) return null;
  const perDay = sxy / sxx;
  return { perDay, at: (x) => my + perDay * ((x - mx) / DAY_MS) };
}

/** The moment of a value: its day at noon, or at its own time ("07:30") when it has one. */
export function moment(day: string, time: string): number {
  return new Date(`${day}T${time || "12:00"}:00`).getTime();
}
