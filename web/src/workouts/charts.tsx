// Twee kleine grafieken voor Workouts (staven per week, een lijn door de tijd), met de waarden
// ook als tabel voor een schermlezer.

import type { JSX } from "react";

export interface BarRow {
  key: string;
  label: string;
  value: number;
  text: string;
}

export function BarChart({ title, rows }: { title: string; rows: readonly BarRow[] }): JSX.Element {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <section className="wo-card">
      <h2>{title}</h2>
      <div className="wo-bars" aria-hidden="true">
        {rows.map((r) => (
          <div key={r.key} className="wo-bar" title={`${r.label}: ${r.text}`}>
            <span className="wo-bar-fill" style={{ height: `${(r.value / max) * 100}%` }} />
            <span className="wo-bar-label">{r.label}</span>
          </div>
        ))}
      </div>
      <table className="sr-only">
        <caption>{title}</caption>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key}>
              <th scope="row">{r.label}</th>
              <td>{r.text}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export interface LinePoint {
  /** ms sinds 1970 */
  x: number;
  y: number;
  label: string;
  text: string;
}

/** An extra line over the points (an average, a trend): drawn without dots, named in the legend. */
export interface ExtraLine {
  key: string;
  label: string;
  points: readonly { x: number; y: number }[];
}

export function LineChart({
  title,
  points,
  lines = [],
  series,
  bars = false,
  zero = "0",
}: {
  title: string;
  points: readonly LinePoint[];
  lines?: readonly ExtraLine[];
  /** The name of the points themselves in the legend (only shown with extra lines). */
  series?: string;
  /** Bars instead of a line: for totals per day (steps, sleep). They stand on zero. */
  bars?: boolean;
  /** The text at the foot of a chart with bars. */
  zero?: string;
}): JSX.Element | null {
  if (points.length === 0) return null;
  const W = 600;
  const H = 180;
  const xs = points.map((p) => p.x);
  const ys = [...points, ...lines.flatMap((l) => l.points)].map((p) => p.y);
  const x0 = Math.min(...xs);
  const x1 = Math.max(...xs);
  const lo = Math.min(...ys);
  const hi = Math.max(...ys);
  const pad = (hi - lo || Math.max(1, hi * 0.05)) * 0.1;
  const onZero = bars && lo >= 0;
  const y0 = onZero ? 0 : lo - pad;
  const y1 = hi + pad;
  const barW = Math.max(2, Math.min(24, ((W - 16) / points.length) * 0.7));
  const P = bars ? 8 + barW / 2 : 8;
  const px = (x: number) => (x1 === x0 ? W / 2 : P + ((x - x0) / (x1 - x0)) * (W - 2 * P));
  const py = (y: number) => H - 8 - ((y - y0) / (y1 - y0 || 1)) * (H - 16);
  const path = (list: readonly { x: number; y: number }[]) => list.map((p) => `${px(p.x).toFixed(1)},${py(p.y).toFixed(1)}`).join(" ");
  return (
    <section className="wo-card">
      <h2>{title}</h2>
      <div className="wo-line-wrap">
        <span className="wo-line-axis muted" aria-hidden="true">
          <span>{points.reduce((a, b) => (b.y > a.y ? b : a)).text}</span>
          <span>{onZero ? zero : points.reduce((a, b) => (b.y < a.y ? b : a)).text}</span>
        </span>
        <svg className="wo-line" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
          {bars ? (
            points.map((p) => (
              <rect key={`${p.x}-${p.y}`} x={px(p.x) - barW / 2} y={Math.min(py(p.y), py(y0))} width={barW} height={Math.max(1, Math.abs(py(y0) - py(p.y)))}>
                <title>{`${p.label}: ${p.text}`}</title>
              </rect>
            ))
          ) : (
            <>
              <polyline points={path(points)} />
              {points.map((p) => (
                <circle key={`${p.x}-${p.y}`} cx={px(p.x)} cy={py(p.y)} r={3}>
                  <title>{`${p.label}: ${p.text}`}</title>
                </circle>
              ))}
            </>
          )}
          {lines.map((l, i) => (
            <polyline key={l.key} className={`wo-line-extra wo-line-${i + 1}`} points={path(l.points)} />
          ))}
        </svg>
      </div>
      {lines.length > 0 && (
        <ul className="wo-legend" aria-hidden="true">
          {series && (
            <li>
              <span className="wo-legend-mark" />
              {series}
            </li>
          )}
          {lines.map((l, i) => (
            <li key={l.key}>
              <span className={`wo-legend-mark wo-line-${i + 1}`} />
              {l.label}
            </li>
          ))}
        </ul>
      )}
      <table className="sr-only">
        <caption>{title}</caption>
        <tbody>
          {points.map((p) => (
            <tr key={`${p.x}-${p.y}`}>
              <th scope="row">{p.label}</th>
              <td>{p.text}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
