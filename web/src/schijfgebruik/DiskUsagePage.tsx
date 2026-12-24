// /schijfgebruik (plugin schijfgebruik, docs/schijfgebruik.md): what takes up the space, like
// QDirStat. A map, the largest files and folders, the usage per type and age, and for
// administrators the disk of the server. ?map=<id> is the folder, so back and reload work.

import { type JSX, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { crossApi } from "../crossApi";
import { useCurrentUser } from "../currentUser";
import { errorText, fmt, type MessageKey, t } from "../i18n";
import { Link, nodeHref } from "../links";
import { navigate, type RouteProps, useQueryParam } from "../router";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { Tabs } from "../ui/Tabs";
import { toast } from "../ui/toast";
import "./disk.css";
import { split, squarify, total, type Usage } from "./treemap";

const API = "/api/v1/schijfgebruik";
const TYPES = ["image", "video", "audio", "pdf", "document", "spreadsheet", "presentation", "other"] as const;
const AGES = ["month", "year", "two_years", "five_years", "older"] as const;
const TABS = ["kaart", "bestanden", "mappen", "soorten"] as const;

const fail = (e: unknown) => toast(errorText(e), { kind: "error" });
const typeOf = (type: string | undefined) =>
  (TYPES as readonly string[]).includes(type ?? "") ? (type as string) : "other";
const typeName = (type: string) =>
  t(`schijfgebruik.types.${typeOf(type) === "other" ? "rest" : typeOf(type)}` as MessageKey);
const ageName = (age: string) => t(`schijfgebruik.ages.${age}` as MessageKey);
const percent = (part: number, all: number) =>
  fmt.number(all ? part / all : 0, { style: "percent", maximumFractionDigits: 1 });

interface FolderUsage {
  path: { id: string; name: string }[];
  folder: Usage & { id: string };
  items: (Usage & { id: string; modified_at?: string })[];
  rest: number;
}

export default function DiskUsagePage({ params }: RouteProps): JSX.Element {
  const user = useCurrentUser();
  const [folder] = useQueryParam("map");
  const admin = user?.role === "admin";
  const tab = params.tab === "server" && admin ? "server" : (TABS.find((x) => x === params.tab) ?? "kaart");
  const query = folder ? `?${new URLSearchParams({ map: folder })}` : "";
  const [data, setData] = useState<FolderUsage | null>(null);
  const [problem, setProblem] = useState("");

  const load = useCallback(() => {
    setProblem("");
    api
      .request<FolderUsage>("GET", `${API}${folder ? `?${new URLSearchParams({ folder })}` : ""}`)
      .then(setData, (e) => setProblem(errorText(e)));
  }, [folder]);
  useEffect(load, [load]);

  return (
    <main className="du-page">
      <PageTitle>{t("schijfgebruik.title")}</PageTitle>
      <Tabs
        label={t("schijfgebruik.title")}
        current={tab}
        tabs={[...TABS, ...(admin ? (["server"] as const) : [])].map((id) => ({
          id,
          label: t(`schijfgebruik.tabs.${id}`),
          href: `/schijfgebruik/${id}${id === "server" ? "" : query}`,
        }))}
      />
      {tab === "server" ? (
        <Server />
      ) : (
        <>
          {data && (
            <nav className="du-path" aria-label={t("schijfgebruik.path")}>
              {data.path.map((p, i) => (
                <span key={p.id}>
                  {i > 0 && <span className="muted"> / </span>}
                  <Link to={`/schijfgebruik/${tab}${i ? `?${new URLSearchParams({ map: p.id })}` : ""}`}>
                    {i ? p.name : t("schijfgebruik.everything")}
                  </Link>
                </span>
              ))}
              <span className="muted">
                {fmt.bytes(total(data.folder))} · {t("schijfgebruik.files", { n: data.folder.files })}
                {!!data.folder.versions &&
                  ` · ${t("schijfgebruik.ofVersions", { size: fmt.bytes(data.folder.versions) })}`}
              </span>
            </nav>
          )}
          {problem && <p role="alert">{problem}</p>}
          {!data && !problem && <Spinner />}
          {data && tab === "kaart" && <FolderMap data={data} onChanged={load} />}
          {data && tab === "bestanden" && <LargestFiles folder={folder} onChanged={load} />}
          {data && tab === "mappen" && <LargestFolders folder={folder} />}
          {data && tab === "soorten" && <Overview folder={folder} query={query} onChanged={load} />}
        </>
      )}
    </main>
  );
}

async function toTrash(ids: string[], name: string, done: () => void): Promise<void> {
  const ok = await confirm({
    title: t("schijfgebruik.trash"),
    message: ids.length === 1 ? t("schijfgebruik.trashOne", { name }) : t("schijfgebruik.trashMany", { n: ids.length }),
    confirm: t("schijfgebruik.trash"),
    danger: true,
  });
  if (!ok) return;
  try {
    const r = await crossApi.trash(ids);
    const failed = r.results.filter((x) => !x.ok).length;
    if (failed) toast(t("schijfgebruik.trashFailed", { n: failed }), { kind: "error" });
    else toast(t("schijfgebruik.trashed"));
  } catch (e) {
    fail(e);
  }
  done();
}

// --- the map ------------------------------------------------------------------------------------

/** Blocks in a box of the width of the page. A folder shows what is in it as smaller blocks. */
function Treemap({ items, rest, onOpen }: { items: Usage[]; rest: number; onOpen(u: Usage): void }): JSX.Element {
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
  const [shown, small] = useMemo(() => split(items, all), [items, all]);
  const rects = squarify([...shown.map(total), small], { x: 0, y: 0, w: width, h: height });
  const last = rects[shown.length];
  const box = (r: { x: number; y: number; w: number; h: number }) => ({ left: r.x, top: r.y, width: r.w, height: r.h });

  return (
    <div ref={ref} className="du-map" style={{ height }}>
      {width > 0 &&
        shown.map((u, i) => {
          const r = rects[i];
          const label = `${u.name} · ${fmt.bytes(total(u))} · ${percent(total(u), all)}`;
          const head = r.h > 46 ? 22 : 0;
          const inner = u.children?.length && r.w > 60 && r.h > 60 ? split(u.children, total(u), 0.01) : null;
          const innerRects = inner
            ? squarify([...inner[0].map(total), inner[1]], { x: 3, y: head, w: r.w - 8, h: r.h - head - 5 })
            : [];
          return (
            <button
              type="button"
              key={u.id ?? u.name}
              className={`du-block t-${u.kind === "file" || !u.children?.length ? typeOf(u.type) : "folder"}`}
              style={box(r)}
              title={label}
              aria-label={label}
              onClick={() => onOpen(u)}
            >
              {inner?.[0].map((c, j) => (
                <span
                  key={c.id ?? c.name}
                  className={`du-inner t-${typeOf(c.type)}`}
                  style={box(innerRects[j])}
                  title={`${u.name} / ${c.name} · ${fmt.bytes(total(c))}`}
                />
              ))}
              {r.w > 50 && r.h > 20 && (
                <span className="du-label">
                  {u.name} <span className="du-size">{fmt.bytes(total(u))}</span>
                </span>
              )}
            </button>
          );
        })}
      {width > 0 && small > 0 && last.w > 2 && last.h > 2 && (
        <div className="du-block du-rest" style={box(last)} title={`${t("schijfgebruik.rest")} · ${fmt.bytes(small)}`}>
          {last.w > 70 && last.h > 20 && <span className="du-label">{t("schijfgebruik.rest")}</span>}
        </div>
      )}
    </div>
  );
}

function Legend(): JSX.Element {
  return (
    <ul className="du-legend">
      {TYPES.map((x) => (
        <li key={x}>
          <span className={`du-key t-${x}`} /> {typeName(x)}
        </li>
      ))}
    </ul>
  );
}

function FolderMap({ data, onChanged }: { data: FolderUsage; onChanged(): void }): JSX.Element {
  const here = data.folder.id;
  const open = (u: Usage) => {
    if (!u.id) return;
    navigate(
      u.kind === "dir"
        ? `/schijfgebruik/kaart?${new URLSearchParams({ map: u.id })}`
        : nodeHref({ id: u.id, kind: "file", parent_id: here }),
    );
  };
  const all = total(data.folder);
  if (!all) return <p className="muted">{t("schijfgebruik.empty")}</p>;
  return (
    <>
      <p className="muted">{t("schijfgebruik.mapIntro")}</p>
      <Treemap items={data.items} rest={data.rest} onOpen={open} />
      <Legend />
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>{t("schijfgebruik.name")}</th>
              <th className="num">{t("schijfgebruik.size")}</th>
              <th className="num">{t("schijfgebruik.share")}</th>
              <th className="num">{t("schijfgebruik.count")}</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data.items.map((u) => (
              <tr key={u.id}>
                <td className="du-name">
                  <button type="button" className="du-link" onClick={() => open(u)}>
                    {u.name}
                    {u.kind === "dir" && "/"}
                  </button>
                </td>
                <td className="num">{fmt.bytes(total(u))}</td>
                <td className="num">{percent(total(u), all)}</td>
                <td className="num">{u.kind === "dir" ? fmt.number(u.files) : ""}</td>
                <td className="num">
                  <Button onClick={() => void toTrash([u.id], u.name, onChanged)}>{t("schijfgebruik.trash")}</Button>
                </td>
              </tr>
            ))}
            {data.rest > 0 && (
              <tr>
                <td className="muted">{t("schijfgebruik.rest")}</td>
                <td className="num">{fmt.bytes(data.rest)}</td>
                <td className="num">{percent(data.rest, all)}</td>
                <td />
                <td />
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}

// --- the lists ----------------------------------------------------------------------------------

interface BigFile {
  id: string;
  parent_id: string;
  name: string;
  type: string;
  size: number;
  modified_at: string;
  path: string;
}

function LargestFiles({ folder, onChanged }: { folder: string | null; onChanged(): void }): JSX.Element {
  const [type, setType] = useQueryParam("soort");
  const [age, setAge] = useQueryParam("leeftijd");
  const [mime] = useQueryParam("mime");
  const [sort, setSort] = useState("size");
  const [items, setItems] = useState<BigFile[] | null>(null);
  const [more, setMore] = useState(false);
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set());
  const asked = useRef(0);

  const load = useCallback(
    async (offset: number) => {
      const mine = ++asked.current;
      const q = new URLSearchParams({ sort, offset: String(offset) });
      if (folder) q.set("folder", folder);
      if (type) q.set("type", type);
      if (age) q.set("age", age);
      if (mime) q.set("mime", mime);
      try {
        const r = await api.request<{ items: BigFile[]; more: boolean }>("GET", `${API}/bestanden?${q}`);
        if (mine !== asked.current) return;
        setItems((old) => (offset && old ? [...old, ...r.items] : r.items));
        setMore(r.more);
      } catch (e) {
        fail(e);
      }
    },
    [folder, type, age, mime, sort],
  );
  useEffect(() => {
    setChosen(new Set());
    void load(0);
  }, [load]);

  const picked = (items ?? []).filter((f) => chosen.has(f.id));
  return (
    <>
      <div className="du-bar">
        <select
          value={type ?? ""}
          onChange={(e) => setType(e.target.value || null)}
          aria-label={t("schijfgebruik.type")}
        >
          <option value="">{t("schijfgebruik.allTypes")}</option>
          {TYPES.map((x) => (
            <option key={x} value={x}>
              {typeName(x)}
            </option>
          ))}
        </select>
        <select value={age ?? ""} onChange={(e) => setAge(e.target.value || null)} aria-label={t("schijfgebruik.age")}>
          <option value="">{t("schijfgebruik.allAges")}</option>
          {AGES.map((x) => (
            <option key={x} value={x}>
              {ageName(x)}
            </option>
          ))}
        </select>
        <select value={sort} onChange={(e) => setSort(e.target.value)} aria-label={t("schijfgebruik.sort")}>
          <option value="size">{t("schijfgebruik.sortSize")}</option>
          <option value="old">{t("schijfgebruik.sortOld")}</option>
          <option value="new">{t("schijfgebruik.sortNew")}</option>
        </select>
        {picked.length > 0 && (
          <Button
            variant="danger"
            onClick={() =>
              void toTrash([...chosen], picked[0].name, () => {
                setChosen(new Set());
                void load(0);
                onChanged();
              })
            }
          >
            {t("schijfgebruik.trashPicked", {
              n: picked.length,
              size: fmt.bytes(picked.reduce((a, f) => a + f.size, 0)),
            })}
          </Button>
        )}
      </div>
      {mime && <p className="muted">{mime}</p>}
      {!items && <Spinner />}
      {items?.length === 0 && <p className="muted">{t("schijfgebruik.empty")}</p>}
      {!!items?.length && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th />
                <th>{t("schijfgebruik.name")}</th>
                <th className="num">{t("schijfgebruik.size")}</th>
                <th>{t("schijfgebruik.type")}</th>
                <th>{t("schijfgebruik.changed")}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((f) => (
                <tr key={f.id}>
                  <td>
                    <input
                      type="checkbox"
                      checked={chosen.has(f.id)}
                      aria-label={t("schijfgebruik.pick", { name: f.name })}
                      onChange={(e) =>
                        setChosen((old) => {
                          const next = new Set(old);
                          if (e.target.checked) next.add(f.id);
                          else next.delete(f.id);
                          return next;
                        })
                      }
                    />
                  </td>
                  <td className="du-name">
                    <Link to={nodeHref({ id: f.id, kind: "file", parent_id: f.parent_id })}>{f.name}</Link>
                    <small className="muted">{f.path}</small>
                  </td>
                  <td className="num">{fmt.bytes(f.size)}</td>
                  <td>{typeName(f.type)}</td>
                  <td>{fmt.date(f.modified_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {more && <Button onClick={() => void load(items?.length ?? 0)}>{t("schijfgebruik.more")}</Button>}
    </>
  );
}

function LargestFolders({ folder }: { folder: string | null }): JSX.Element {
  const [items, setItems] = useState<(Usage & { id: string; path: string })[] | null>(null);
  useEffect(() => {
    api
      .request<{
        items: (Usage & { id: string; path: string })[];
      }>("GET", `${API}/mappen${folder ? `?${new URLSearchParams({ folder })}` : ""}`)
      .then((r) => setItems(r.items), fail);
  }, [folder]);
  if (!items) return <Spinner />;
  return (
    <>
      <p className="muted">{t("schijfgebruik.foldersIntro")}</p>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>{t("schijfgebruik.folder")}</th>
              <th className="num">{t("schijfgebruik.size")}</th>
              <th className="num">{t("schijfgebruik.count")}</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {items.map((f) => (
              <tr key={f.id}>
                <td className="du-name">
                  <Link to={`/map/${f.id}`}>{f.path || t("schijfgebruik.everything")}</Link>
                </td>
                <td className="num">{fmt.bytes(f.size)}</td>
                <td className="num">{fmt.number(f.files)}</td>
                <td className="num">
                  <Link to={`/schijfgebruik/kaart?${new URLSearchParams({ map: f.id })}`}>
                    {t("schijfgebruik.tabs.kaart")}
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

// --- per type and age, and cleaning up ------------------------------------------------------------

interface Group {
  key: string;
  size: number;
  files: number;
}
interface Summary {
  types: Group[];
  kinds: Group[];
  ages: Group[];
  versions: { size: number; count: number };
  trash: number;
  duplicates: number;
}

function Bars({
  title,
  groups,
  name,
  href,
  color,
}: {
  title: string;
  groups: Group[];
  name(key: string): string;
  href(key: string): string;
  color?(key: string): string;
}): JSX.Element {
  const max = Math.max(1, ...groups.map((g) => g.size));
  const all = groups.reduce((a, g) => a + g.size, 0);
  return (
    <section>
      <h2>{title}</h2>
      <ul className="du-bars">
        {groups.map((g) => (
          <li key={g.key}>
            <Link to={href(g.key)}>
              <span>{name(g.key)}</span>
              <span className="muted">
                {fmt.bytes(g.size)} · {percent(g.size, all)} · {t("schijfgebruik.files", { n: g.files })}
              </span>
              <span className="du-line">
                <span
                  className={`du-track t-${color ? color(g.key) : "image"}`}
                  style={{ width: `${Math.max(0.5, (g.size / max) * 100)}%` }}
                />
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Overview({
  folder,
  query,
  onChanged,
}: {
  folder: string | null;
  query: string;
  onChanged(): void;
}): JSX.Element {
  const [data, setData] = useState<Summary | null>(null);
  const [keep, setKeep] = useState(0);
  const [days, setDays] = useState(0);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => {
    api
      .request<Summary>("GET", `${API}/overzicht${folder ? `?${new URLSearchParams({ folder })}` : ""}`)
      .then(setData, fail);
  }, [folder]);
  useEffect(load, [load]);
  if (!data) return <Spinner />;
  const files = (key: string, value: string) => {
    const q = new URLSearchParams(query);
    q.set(key, value);
    return `/schijfgebruik/bestanden?${q}`;
  };

  async function clean(): Promise<void> {
    const ok = await confirm({
      title: t("schijfgebruik.cleanVersions"),
      message: t("schijfgebruik.cleanText"),
      confirm: t("schijfgebruik.cleanVersions"),
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    try {
      const r = await api.request<{ removed: number; bytes: number }>("POST", `${API}/versies`, {
        folder,
        keep,
        older_days: days,
      });
      toast(t("schijfgebruik.cleaned", { n: r.removed, size: fmt.bytes(r.bytes) }));
      load();
      onChanged();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="du-overview">
      <Bars
        title={t("schijfgebruik.perType")}
        groups={data.types}
        name={typeName}
        color={typeOf}
        href={(k) => files("soort", k)}
      />
      <Bars
        title={t("schijfgebruik.perAge")}
        groups={AGES.flatMap((a) => data.ages.filter((g) => g.key === a))}
        name={ageName}
        href={(k) => files("leeftijd", k)}
      />
      <Bars
        title={t("schijfgebruik.perKind")}
        groups={data.kinds.filter((g) => g.key).slice(0, 15)}
        name={(k) => k}
        href={(k) => files("mime", k)}
      />
      <section>
        <h2>{t("schijfgebruik.cleanUp")}</h2>
        <h3>{t("schijfgebruik.versions", { n: data.versions.count, size: fmt.bytes(data.versions.size) })}</h3>
        {data.versions.count > 0 && (
          <div className="du-bar">
            <label>
              {t("schijfgebruik.keep")}{" "}
              <select value={keep} onChange={(e) => setKeep(Number(e.target.value))}>
                {[0, 1, 2, 5, 10].map((n) => (
                  <option key={n} value={n}>
                    {t("schijfgebruik.keepN", { n })}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t("schijfgebruik.olderThan")}{" "}
              <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
                {[0, 7, 30, 90, 365].map((n) => (
                  <option key={n} value={n}>
                    {n ? t("schijfgebruik.days", { n }) : t("schijfgebruik.anyAge")}
                  </option>
                ))}
              </select>
            </label>
            <Button variant="danger" busy={busy} onClick={() => void clean()}>
              {t("schijfgebruik.cleanVersions")}
            </Button>
          </div>
        )}
        <p>
          <Link to="/prullenbak">{t("schijfgebruik.inTrash", { size: fmt.bytes(data.trash) })}</Link>
        </p>
        <p>
          <Link to="/dubbel">{t("schijfgebruik.duplicates", { size: fmt.bytes(data.duplicates) })}</Link>{" "}
          <span className="muted">{t("schijfgebruik.duplicatesHint")}</span>
        </p>
      </section>
    </div>
  );
}

// --- the disk of the server (administrators) ------------------------------------------------------

interface ServerUsage {
  roots: { id: string; path: string }[];
  root: string;
  path: string;
  size: number;
  files: number;
  items: Usage[];
  rest: number;
  complete: boolean;
  disk: { total: number; used: number; free: number };
}

function Server(): JSX.Element {
  const [root, setRoot] = useState("data");
  const [path, setPath] = useState("");
  const [data, setData] = useState<ServerUsage | null>(null);
  const [problem, setProblem] = useState("");
  const [again, setAgain] = useState(0);

  useEffect(() => {
    const stop = new AbortController();
    setData(null);
    setProblem("");
    api
      .request<ServerUsage>("GET", `${API}/server?${new URLSearchParams({ root, path })}`, undefined, {
        signal: stop.signal,
      })
      .then(
        (r) => !stop.signal.aborted && setData(r),
        (e) => !stop.signal.aborted && setProblem(errorText(e)),
      );
    return () => stop.abort();
  }, [root, path, again]);

  const parts = path ? path.split("/") : [];
  const all = (data?.size ?? 0) || 1;
  const open = (u: Usage) => {
    if (u.kind === "dir") setPath([...parts, u.name].join("/"));
  };
  const known = data?.roots ?? [{ id: root, path: "" }];
  return (
    <>
      <p className="muted">{t("schijfgebruik.serverIntro")}</p>
      <div className="du-bar">
        <select
          value={root}
          aria-label={t("schijfgebruik.disk")}
          onChange={(e) => {
            setRoot(e.target.value);
            setPath("");
          }}
        >
          {known.map((r) => (
            <option key={r.id} value={r.id}>
              {t(`schijfgebruik.roots.${r.id}` as MessageKey)} {r.path}
            </option>
          ))}
        </select>
        <Button onClick={() => setAgain((n) => n + 1)}>{t("schijfgebruik.again")}</Button>
      </div>
      <nav className="du-path" aria-label={t("schijfgebruik.path")}>
        <button type="button" className="du-link" onClick={() => setPath("")}>
          {data?.roots.find((r) => r.id === root)?.path ?? "/"}
        </button>
        {parts.map((p, i) => (
          <span key={i}>
            <span className="muted"> / </span>
            <button type="button" className="du-link" onClick={() => setPath(parts.slice(0, i + 1).join("/"))}>
              {p}
            </button>
          </span>
        ))}
      </nav>
      {problem && <p role="alert">{problem}</p>}
      {!data && !problem && (
        <p>
          <Spinner inline /> {t("schijfgebruik.reading")}
        </p>
      )}
      {data && (
        <>
          <p>
            <strong>{fmt.bytes(data.size)}</strong> · {t("schijfgebruik.files", { n: data.files })} ·{" "}
            <span className="muted">
              {t("schijfgebruik.diskState", {
                used: fmt.bytes(data.disk.used),
                total: fmt.bytes(data.disk.total),
                free: fmt.bytes(data.disk.free),
              })}
            </span>
          </p>
          {!data.complete && <p role="status">{t("schijfgebruik.incomplete")}</p>}
          <Treemap items={data.items} rest={data.rest} onOpen={open} />
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>{t("schijfgebruik.name")}</th>
                  <th className="num">{t("schijfgebruik.size")}</th>
                  <th className="num">{t("schijfgebruik.share")}</th>
                  <th className="num">{t("schijfgebruik.count")}</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((u) => (
                  <tr key={u.name}>
                    <td className="du-name">
                      {u.kind === "dir" ? (
                        <button type="button" className="du-link" onClick={() => open(u)}>
                          {u.name}/
                        </button>
                      ) : (
                        u.name
                      )}
                      {u.kind === "mount" && <small className="muted">{t("schijfgebruik.mount")}</small>}
                      {u.kind === "denied" && <small className="muted">{t("schijfgebruik.denied")}</small>}
                    </td>
                    <td className="num">{fmt.bytes(u.size)}</td>
                    <td className="num">{percent(u.size, all)}</td>
                    <td className="num">{u.kind === "file" ? "" : fmt.number(u.files)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
