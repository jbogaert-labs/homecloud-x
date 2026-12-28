// /schijfgebruik (plugin schijfgebruik, docs/schijfgebruik.md): what takes up the space, like
// QDirStat. A map, the largest files and folders, the usage per type, year and size, what can be
// cleaned up, and for administrators the disks of the server (ServerDisk.tsx). ?map=<id> is the
// folder, so back and reload work.

import { type FormEvent, type JSX, lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { crossApi } from "../crossApi";
import { useCurrentUser } from "../currentUser";
import { collator, errorText, fmt, type MessageKey, t } from "../i18n";
import { Link, nodeHref } from "../links";
import { navigate, type RouteProps, useQueryParam } from "../router";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { Tabs } from "../ui/Tabs";
import { toast } from "../ui/toast";
import "./disk.css";
import {
  API,
  Bars,
  fail,
  type Group,
  Legend,
  type Order,
  percent,
  SIZES,
  SortHead,
  sizeRange,
  Treemap,
  TYPES,
  typeName,
  typeOf,
} from "./shared";
import { total, type Usage } from "./treemap";

// The disks of the server are for administrators only: their code loads when the tab opens
const ServerDisk = lazy(() => import("./ServerDisk"));

const AGES = ["month", "year", "two_years", "five_years", "older"] as const;
const TABS = ["kaart", "bestanden", "mappen", "soorten"] as const;

const ageName = (age: string) => t(`schijfgebruik.ages.${age}` as MessageKey);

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
    <main className="du-page wide">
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
        <Suspense fallback={<Spinner />}>
          <ServerDisk />
        </Suspense>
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
          {data && tab === "mappen" && <LargestFolders folder={folder} onChanged={load} />}
          {data && tab === "soorten" && <Overview folder={folder} query={query} onChanged={load} />}
        </>
      )}
    </main>
  );
}

async function toTrash(ids: string[], name: string, done: () => void, folders = false): Promise<void> {
  const many = folders ? "schijfgebruik.trashFolders" : "schijfgebruik.trashMany";
  const ok = await confirm({
    title: t("schijfgebruik.trash"),
    message: ids.length === 1 ? t("schijfgebruik.trashOne", { name }) : t(many, { n: ids.length }),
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

type MapSort = "name" | "size" | "files" | "modified";

function FolderMap({ data, onChanged }: { data: FolderUsage; onChanged(): void }): JSX.Element {
  const here = data.folder.id;
  const [order, setOrder] = useState<Order<MapSort>>({ key: "size", desc: true });
  const open = (u: Usage, trail: Usage[] = []) => {
    if (!u.id) return;
    navigate(
      u.kind === "dir"
        ? `/schijfgebruik/kaart?${new URLSearchParams({ map: u.id })}`
        : nodeHref({ id: u.id, kind: "file", parent_id: trail.at(-1)?.id ?? here }),
    );
  };
  const rows = useMemo(() => {
    const value = (u: FolderUsage["items"][number]): number =>
      order.key === "size" ? total(u) : order.key === "files" ? u.files : Date.parse(u.modified_at ?? "") || 0;
    const sorted = [...data.items].sort((a, b) =>
      order.key === "name" ? collator.compare(a.name, b.name) : value(a) - value(b),
    );
    return order.desc ? sorted.reverse() : sorted;
  }, [data.items, order]);
  const all = total(data.folder);
  if (!all) return <p className="muted">{t("schijfgebruik.empty")}</p>;
  const head = (id: MapSort, label: string, num = true) => (
    <SortHead id={id} order={order} onSort={setOrder} num={num}>
      {label}
    </SortHead>
  );
  return (
    <>
      <p className="muted">{t("schijfgebruik.mapIntro")}</p>
      <Treemap items={data.items} rest={data.rest} onOpen={open} />
      <Legend />
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              {head("name", t("schijfgebruik.name"), false)}
              {head("size", t("schijfgebruik.size"))}
              <th className="num">{t("schijfgebruik.share")}</th>
              {head("files", t("schijfgebruik.count"))}
              {head("modified", t("schijfgebruik.changed"), false)}
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map((u) => (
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
                <td>{u.modified_at ? fmt.date(u.modified_at) : ""}</td>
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
                <td colSpan={3} />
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
  const [mime, setMime] = useQueryParam("mime");
  const [year, setYear] = useQueryParam("jaar");
  const [month, setMonth] = useQueryParam("maand");
  const [size, setSize] = useQueryParam("klasse");
  const [junk, setJunk] = useQueryParam("rommel");
  const [q, setQ] = useQueryParam("q");
  const [text, setText] = useState(q ?? "");
  const [sort, setSort] = useState("size");
  const [items, setItems] = useState<BigFile[] | null>(null);
  const [more, setMore] = useState(false);
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set());
  const asked = useRef(0);

  const load = useCallback(
    async (offset: number) => {
      const mine = ++asked.current;
      const query = new URLSearchParams({ sort, offset: String(offset) });
      if (folder) query.set("folder", folder);
      if (type) query.set("type", type);
      if (age) query.set("age", age);
      if (mime) query.set("mime", mime);
      if (year) query.set("year", year);
      if (year && month) query.set("month", month);
      if (size) query.set("klasse", size);
      if (junk) query.set("junk", "true");
      if (q) query.set("q", q);
      try {
        const r = await api.request<{ items: BigFile[]; more: boolean }>("GET", `${API}/bestanden?${query}`);
        if (mine !== asked.current) return;
        setItems((old) => (offset && old ? [...old, ...r.items] : r.items));
        setMore(r.more);
      } catch (e) {
        fail(e);
      }
    },
    [folder, type, age, mime, year, month, size, junk, q, sort],
  );
  useEffect(() => {
    setChosen(new Set());
    void load(0);
  }, [load]);
  useEffect(() => setText(q ?? ""), [q]);

  const picked = (items ?? []).filter((f) => chosen.has(f.id));
  const klasse = size ? Number(size) : -1;
  // What narrows the list down without a control of its own here: each can be taken away
  const only: [string, () => void][] = [];
  if (year && month)
    only.push([t("schijfgebruik.only.month", { month: `${year}-${month.padStart(2, "0")}` }), () => setMonth(null)]);
  else if (year) only.push([t("schijfgebruik.only.year", { year }), () => setYear(null)]);
  if (klasse >= 0 && klasse < SIZES.length)
    only.push([
      t("schijfgebruik.only.size", { range: sizeRange(SIZES[klasse], SIZES[klasse + 1]) }),
      () => setSize(null),
    ]);
  if (junk) only.push([t("schijfgebruik.only.junk"), () => setJunk(null)]);
  if (mime) only.push([t("schijfgebruik.only.kind", { mime }), () => setMime(null)]);
  if (q) only.push([t("schijfgebruik.only.name", { text: q }), () => setQ(null)]);
  const search = (e: FormEvent) => {
    e.preventDefault();
    setQ(text.trim() || null);
  };
  return (
    <>
      <form className="du-bar" onSubmit={search} role="search">
        <input
          type="search"
          value={text}
          maxLength={200}
          onChange={(e) => setText(e.target.value)}
          aria-label={t("schijfgebruik.nameFilter")}
          placeholder={t("schijfgebruik.nameFilterHint")}
        />
        <Button type="submit">{t("schijfgebruik.filterGo")}</Button>
      </form>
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
          <option value="small">{t("schijfgebruik.sortSmall")}</option>
          <option value="old">{t("schijfgebruik.sortOld")}</option>
          <option value="new">{t("schijfgebruik.sortNew")}</option>
          <option value="name">{t("schijfgebruik.sortName")}</option>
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
      {only.length > 0 && (
        <p className="du-chips">
          {only.map(([label, clear]) => (
            <button
              type="button"
              key={label}
              className="du-chip"
              onClick={clear}
              aria-label={t("schijfgebruik.clearFilter", { filter: label })}
            >
              {label} <span aria-hidden="true">×</span>
            </button>
          ))}
        </p>
      )}
      {junk && <p className="muted">{t("schijfgebruik.junkHint")}</p>}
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

type FolderRow = Usage & { id: string; path: string };

function LargestFolders({ folder, onChanged }: { folder: string | null; onChanged(): void }): JSX.Element {
  const [emptyParam, setEmpty] = useQueryParam("leeg");
  const empty = !!emptyParam;
  const [items, setItems] = useState<FolderRow[] | null>(null);
  const load = useCallback(() => {
    const q = new URLSearchParams();
    if (folder) q.set("folder", folder);
    if (empty) q.set("leeg", "true");
    const qs = q.toString();
    setItems(null);
    api.request<{ items: FolderRow[] }>("GET", `${API}/mappen${qs ? `?${qs}` : ""}`).then((r) => setItems(r.items), fail);
  }, [folder, empty]);
  useEffect(load, [load]);
  const done = () => {
    load();
    onChanged();
  };
  return (
    <>
      <div className="du-bar">
        <select
          value={empty ? "leeg" : ""}
          aria-label={t("schijfgebruik.tabs.mappen")}
          onChange={(e) => setEmpty(e.target.value ? "1" : null)}
        >
          <option value="">{t("schijfgebruik.showLargest")}</option>
          <option value="leeg">{t("schijfgebruik.showEmpty")}</option>
        </select>
        {empty && !!items?.length && (
          <Button
            variant="danger"
            onClick={() =>
              void toTrash(
                items.map((f) => f.id),
                items[0].path || items[0].name,
                done,
                true,
              )
            }
          >
            {t("schijfgebruik.trashAllEmpty", { n: items.length })}
          </Button>
        )}
      </div>
      <p className="muted">{t(empty ? "schijfgebruik.emptyIntro" : "schijfgebruik.foldersIntro")}</p>
      {!items && <Spinner />}
      {items?.length === 0 && <p className="muted">{t(empty ? "schijfgebruik.noEmpty" : "schijfgebruik.empty")}</p>}
      {!!items?.length && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>{t("schijfgebruik.folder")}</th>
                {!empty && <th className="num">{t("schijfgebruik.size")}</th>}
                {!empty && <th className="num">{t("schijfgebruik.count")}</th>}
                <th />
              </tr>
            </thead>
            <tbody>
              {items.map((f) => (
                <tr key={f.id}>
                  <td className="du-name">
                    <Link to={`/map/${f.id}`}>{f.path || t("schijfgebruik.everything")}</Link>
                  </td>
                  {!empty && <td className="num">{fmt.bytes(f.size)}</td>}
                  {!empty && <td className="num">{fmt.number(f.files)}</td>}
                  <td className="num">
                    {empty ? (
                      <Button onClick={() => void toTrash([f.id], f.path || f.name, done)}>
                        {t("schijfgebruik.trash")}
                      </Button>
                    ) : (
                      <Link to={`/schijfgebruik/kaart?${new URLSearchParams({ map: f.id })}`}>
                        {t("schijfgebruik.tabs.kaart")}
                      </Link>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

// --- per type and age, and cleaning up ------------------------------------------------------------

interface Summary {
  types: Group[];
  kinds: Group[];
  ages: Group[];
  months: Group[];
  sizes: (Group & { from: number })[];
  junk: { size: number; count: number };
  empty_folders: number;
  versions: { size: number; count: number };
  trash: number;
  duplicates: number;
}

/** How many file types the list shows before "show all" */
const KINDS = 15;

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
  const [year, setYear] = useState("");
  const [allKinds, setAllKinds] = useState(false);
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
  const files = (key: string, value: string, more: Record<string, string> = {}) => {
    const q = new URLSearchParams(query);
    q.set(key, value);
    for (const [k, v] of Object.entries(more)) q.set(k, v);
    return `/schijfgebruik/bestanden?${q}`;
  };
  // Per year: the months of the API added up, the newest year first
  const years = new Map<string, Group>();
  for (const m of data.months) {
    const y = years.get(m.key.slice(0, 4)) ?? { key: m.key.slice(0, 4), size: 0, files: 0 };
    years.set(y.key, { key: y.key, size: y.size + m.size, files: y.files + m.files });
  }
  const perYear = [...years.values()].sort((a, b) => b.key.localeCompare(a.key));
  const kinds = data.kinds.filter((g) => g.key);
  const emptyFolders = `/schijfgebruik/mappen?${new URLSearchParams([...new URLSearchParams(query), ["leeg", "1"]])}`;
  const from = new Map(data.sizes.map((s) => [s.key, s.from]));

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
      <Bars title={t("schijfgebruik.perYear")} groups={perYear} name={(k) => k} href={(k) => files("jaar", k)}>
        <div className="du-bar">
          <select value={year} aria-label={t("schijfgebruik.perMonthOf")} onChange={(e) => setYear(e.target.value)}>
            <option value="">{t("schijfgebruik.perMonthOf")}</option>
            {perYear.map((y) => (
              <option key={y.key} value={y.key}>
                {y.key}
              </option>
            ))}
          </select>
        </div>
      </Bars>
      {year && (
        <Bars
          title={t("schijfgebruik.perMonth", { year })}
          groups={data.months.filter((m) => m.key.startsWith(`${year}-`))}
          name={(k) => k}
          href={(k) => files("jaar", k.slice(0, 4), { maand: String(Number(k.slice(5))) })}
        />
      )}
      <Bars
        title={t("schijfgebruik.perSize")}
        groups={data.sizes}
        name={(k) => sizeRange(from.get(k) ?? 0, SIZES[Number(k) + 1])}
        href={(k) => files("klasse", k)}
        by="files"
      >
        <p className="muted">{t("schijfgebruik.perSizeHint")}</p>
      </Bars>
      <Bars
        title={t("schijfgebruik.perKind")}
        groups={allKinds ? kinds : kinds.slice(0, KINDS)}
        name={(k) => k}
        href={(k) => files("mime", k)}
      >
        {kinds.length > KINDS && (
          <p>
            <Button variant="link" onClick={() => setAllKinds((x) => !x)}>
              {allKinds ? t("schijfgebruik.showFewer") : t("schijfgebruik.showAll", { n: kinds.length })}
            </Button>
          </p>
        )}
      </Bars>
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
        <p>
          {data.junk.count > 0 ? (
            <Link to={files("rommel", "1")}>
              {t("schijfgebruik.junk", { n: data.junk.count, size: fmt.bytes(data.junk.size) })}
            </Link>
          ) : (
            t("schijfgebruik.junk", { n: 0, size: fmt.bytes(0) })
          )}{" "}
          <span className="muted">{t("schijfgebruik.junkHint")}</span>
        </p>
        <p>
          {data.empty_folders > 0 ? (
            <Link to={emptyFolders}>{t("schijfgebruik.emptyFolders", { n: data.empty_folders })}</Link>
          ) : (
            t("schijfgebruik.emptyFolders", { n: 0 })
          )}
        </p>
      </section>
    </div>
  );
}
