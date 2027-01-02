// What the pages of Disk usage share (plugin schijfgebruik): the map, the legend, the bars and
// the head of a column that sorts.

import { type JSX, type MouseEvent, type ReactNode, useLayoutEffect, useMemo, useRef, useState } from "react";
import { errorText, fmt, type MessageKey, t } from "../i18n";
import { Link } from "../links";
import { toast } from "../ui/toast";
import { layout, type Rect, total, type Usage } from "./treemap";

export const API = "/api/v1/schijfgebruik";
export const TYPES = ["image", "video", "audio", "pdf", "document", "spreadsheet", "presentation", "other"] as const;
/** On the disks of the server there is one more: archives and disk images */
const SERVER_TYPES = [...TYPES.slice(0, -1), "archive", "other"] as const;
/** Where the size classes begin, as in the API (app/schijfscan.py: SIZES) */
export const SIZES = [0, 1, ...[10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 30, 32, 34, 36].map((n) => 2 ** n)];

export const fail = (e: unknown) => toast(errorText(e), { kind: "error" });
export const typeOf = (type: string | undefined) =>
  (SERVER_TYPES as readonly string[]).includes(type ?? "") ? (type as string) : "other";
export const typeName = (type: string) =>
  t(`schijfgebruik.types.${typeOf(type) === "other" ? "rest" : typeOf(type)}` as MessageKey);
export const percent = (part: number, all: number) =>
  fmt.number(all ? part / all : 0, { style: "percent", maximumFractionDigits: 1 });
/** "4,0 KB tot 16,0 KB" for a size class; `to` is where the next one begins. */
export const sizeRange = (from: number, to: number | null | undefined) =>
  from === 0
    ? t("schijfgebruik.sizeEmpty")
    : to
      ? t("schijfgebruik.sizeRange", { from: fmt.bytes(from), to: fmt.bytes(to) })
      : t("schijfgebruik.sizeFrom", { from: fmt.bytes(from) });
/** The exact number of bytes, for a tooltip. */
export const exact = (n: number) => t("schijfgebruik.bytes", { n: fmt.number(n) });

const box = (r: Rect) => ({ left: r.x, top: r.y, width: r.w, height: r.h });

/** Blocks in a box of the width of the page. A folder shows what is in it as smaller blocks, and
 * those again, as deep as they stay visible. `onOpen` gets the block and the folders around it. */
export function Treemap({
  items,
  rest,
  onOpen,
}: {
  items: Usage[];
  rest: number;
  onOpen(u: Usage, trail: Usage[]): void;
}): JSX.Element {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const height = width < 600 ? 420 : 520;
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(el.clientWidth);
    const watch = new ResizeObserver(() =>
      setWidth((old) => (Math.abs(old - el.clientWidth) > 2 ? el.clientWidth : old)),
    );
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  const all = items.reduce((a, u) => a + total(u), rest);
  const map = useMemo(() => layout(items, rest, { x: 0, y: 0, w: width, h: height }), [items, rest, width, height]);
  // One listener for all blocks: there can be thousands
  const click = (e: MouseEvent) => {
    const el = (e.target as HTMLElement).closest<HTMLElement>("[data-i]");
    const b = el ? map.blocks[Number(el.dataset.i)] : undefined;
    if (b) onOpen(b.item, b.trail);
  };

  return (
    // The blocks at the top are buttons; what lies inside them is also in the table below
    <div ref={ref} className="du-map" style={{ height }} onClick={click}>
      {map.blocks.map((b, i) => {
        const u = b.item;
        const names = [...b.trail.map((x) => x.name), u.name].join(" / ");
        const label = `${names} · ${fmt.bytes(total(u))} · ${percent(total(u), all)}`;
        const kind = u.kind === "file" || !b.open ? typeOf(u.type) : "folder";
        if (b.trail.length)
          return <span key={i} data-i={i} className={`du-inner t-${kind}`} style={box(b.rect)} title={label} />;
        return (
          <button
            type="button"
            key={i}
            data-i={i}
            className={`du-block t-${kind}`}
            style={box(b.rect)}
            title={label}
            aria-label={label}
          >
            {b.rect.w > 50 && b.rect.h > 20 && (
              <span className="du-label">
                {u.name} <span className="du-size">{fmt.bytes(total(u))}</span>
              </span>
            )}
          </button>
        );
      })}
      {map.rest && (
        <div
          className="du-block du-rest"
          style={box(map.rest)}
          title={`${t("schijfgebruik.rest")} · ${fmt.bytes(all - map.blocks.reduce((a, b) => a + (b.trail.length ? 0 : total(b.item)), 0))}`}
        >
          {map.rest.w > 70 && map.rest.h > 20 && <span className="du-label">{t("schijfgebruik.rest")}</span>}
        </div>
      )}
    </div>
  );
}

/** The colours of the map; with `sizes` also how much each type takes. */
export function Legend({ sizes }: { sizes?: { key: string; size: number }[] }): JSX.Element {
  const known = new Map(sizes?.map((x) => [x.key, x.size]));
  return (
    <ul className="du-legend">
      {(sizes ? SERVER_TYPES.filter((x) => known.has(x)) : TYPES).map((x) => (
        <li key={x}>
          <span className={`du-key t-${x}`} /> {typeName(x)}
          {sizes && <span className="muted"> {fmt.bytes(known.get(x) ?? 0)}</span>}
        </li>
      ))}
    </ul>
  );
}

export interface Group {
  key: string;
  size: number;
  files: number;
}

/** A bar per group, as long as its share of the largest. With `href` each is a link. */
export function Bars({
  title,
  groups,
  name,
  href,
  color,
  by = "size",
  children,
}: {
  title: string;
  groups: Group[];
  name(key: string): string;
  href?(key: string): string;
  color?(key: string): string;
  /** What the length of a bar stands for */
  by?: "size" | "files";
  children?: ReactNode;
}): JSX.Element {
  const max = Math.max(1, ...groups.map((g) => g[by]));
  const all = groups.reduce((a, g) => a + g.size, 0);
  const row = (g: Group) => (
    <>
      <span>{name(g.key)}</span>
      <span className="muted">
        {fmt.bytes(g.size)} · {percent(g.size, all)} · {t("schijfgebruik.files", { n: g.files })}
      </span>
      <span className="du-line">
        <span
          className={`du-track t-${color ? color(g.key) : "image"}`}
          style={{ width: `${Math.max(0.5, (g[by] / max) * 100)}%` }}
        />
      </span>
    </>
  );
  return (
    <section>
      <h2>{title}</h2>
      {children}
      {groups.length === 0 && <p className="muted">{t("schijfgebruik.empty")}</p>}
      <ul className="du-bars">
        {groups.map((g) => (
          <li key={g.key}>{href ? <Link to={href(g.key)}>{row(g)}</Link> : <div className="du-row">{row(g)}</div>}</li>
        ))}
      </ul>
    </section>
  );
}

export interface Order<K extends string> {
  key: K;
  desc: boolean;
}

/** The head of a column you can sort on: a click sorts, a second click turns the order. Numbers
 * start with the largest, names with the A. */
export function SortHead<K extends string>({
  id,
  order,
  onSort,
  num = false,
  children,
}: {
  id: K;
  order: Order<K>;
  onSort(next: Order<K>): void;
  num?: boolean;
  children: ReactNode;
}): JSX.Element {
  const mine = order.key === id;
  return (
    <th className={num ? "num" : undefined} aria-sort={mine ? (order.desc ? "descending" : "ascending") : undefined}>
      <button
        type="button"
        className="du-sort"
        onClick={() => onSort({ key: id, desc: mine ? !order.desc : id !== "name" && id !== "owner" })}
      >
        {children}
        <span aria-hidden="true">{mine ? (order.desc ? " ▼" : " ▲") : ""}</span>
      </button>
    </th>
  );
}

/** Copies a text; says so, also when the browser refuses (http without localhost). */
export async function copy(text: string): Promise<void> {
  try {
    if (!navigator.clipboard) throw new Error("clipboard");
    await navigator.clipboard.writeText(text);
    toast(t("schijfgebruik.copied"));
  } catch {
    toast(t("schijfgebruik.copyFailed"), { kind: "error" });
  }
}
