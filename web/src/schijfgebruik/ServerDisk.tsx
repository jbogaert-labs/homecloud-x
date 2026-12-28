// The tab Server of /schijfgebruik (plugin schijfgebruik, docs/schijfgebruik.md): the disks of the
// server, for administrators. A folder is read once on the server and kept there; everything here
// only looks at what was read. ?schijf= is the root, ?pad= the folder below it and ?toon= the
// view, so back and reload work. Nothing here removes anything.

import { type FormEvent, type JSX, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { errorText, fmt, type MessageKey, t } from "../i18n";
import { Link } from "../links";
import { navigate, useQueryParam } from "../router";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import {
  API,
  Bars,
  copy,
  exact,
  fail,
  Legend,
  type Order,
  percent,
  SortHead,
  sizeRange,
  Treemap,
  typeOf,
} from "./shared";
import type { Usage } from "./treemap";

const SERVER = `${API}/server`;
const VIEWS = ["map", "files", "stats", "search", "disks"] as const;
type ViewId = (typeof VIEWS)[number];
const LISTS = ["largest", "newest", "oldest", "linked", "sparse", "broken"] as const;
const MODES = ["contains", "starts", "exact", "glob"] as const;
const WHAT = ["all", "files", "dirs"] as const;
type SortKey = "name" | "size" | "bytes" | "files" | "dirs" | "modified" | "owner";

interface Where {
  root: string;
  path: string;
}
interface Root {
  id: string;
  path: string;
  kind: string;
  name: string;
}
interface Job extends Partial<Where> {
  full: string;
  files: number;
  dirs: number;
  bytes: number;
  now: string;
  seconds: number;
  here: boolean;
}
interface Item {
  name: string;
  kind: string;
  mount?: boolean;
  type: string;
  size: number;
  bytes: number;
  files?: number;
  dirs?: number;
  modified: number;
  owner?: string;
  group?: string;
  mode?: string;
  links: number;
  flags: string[];
  unread?: number;
  folder?: string;
  at?: Where;
}
interface Read extends Where {
  full: string;
  at: string;
  seconds: number;
  complete: boolean;
  reason: string;
  floor: number;
  cross: boolean;
  source: string;
  host: string;
}
interface View extends Where {
  roots: Root[];
  full: string;
  job: Job | null;
  error: string;
  state: "ready" | "reading" | "unread";
  folder?: Item;
  items?: Item[];
  count?: number;
  more?: { count: number; bytes: number; size: number } | null;
  map?: Usage[];
  types?: { key: string; size: number }[];
  read?: Read;
  unreadable?: (Where & { full: string })[];
  disk?: { total: number; used: number; free: number } | null;
}

/** The address of a folder on this tab. */
function href(at: Where, view: ViewId = "map"): string {
  const q = new URLSearchParams();
  if (at.root !== "data") q.set("schijf", at.root);
  if (at.path) q.set("pad", at.path);
  if (view !== "map") q.set("toon", view);
  const qs = q.toString();
  return `/schijfgebruik/server${qs ? `?${qs}` : ""}`;
}

const when = (seconds: number) => (seconds > 0 ? fmt.date(seconds * 1000) : "");
const rootName = (r: Root) =>
  r.kind === "scan"
    ? `${t("schijfgebruik.roots.scan")}: ${r.name} (${r.path})`
    : `${t(`schijfgebruik.roots.${r.kind}` as MessageKey)} ${r.path}`;

export default function ServerDisk(): JSX.Element {
  const [rootParam] = useQueryParam("schijf");
  const [pathParam] = useQueryParam("pad");
  const [show] = useQueryParam("toon");
  const at: Where = { root: rootParam ?? "data", path: pathParam ?? "" };
  const view = VIEWS.find((v) => v === show) ?? "map";
  const [roots, setRoots] = useState<Root[]>([]);
  const [full, setFull] = useState("");
  const base = roots.find((r) => r.id === at.root)?.path ?? "";
  const parts = at.path ? at.path.split("/") : [];
  const seen = useCallback((r: { roots: Root[]; full: string }) => {
    setRoots(r.roots);
    setFull(r.full);
  }, []);

  return (
    <>
      <p className="muted">{t("schijfgebruik.serverIntro")}</p>
      <nav className="du-views" aria-label={t("schijfgebruik.viewsLabel")}>
        {VIEWS.map((v) => (
          <Link key={v} to={href(at, v)} aria-current={v === view ? "page" : undefined}>
            {t(`schijfgebruik.views.${v}`)}
          </Link>
        ))}
      </nav>
      {view !== "disks" && (
        <>
          <div className="du-bar">
            <select
              value={at.root}
              aria-label={t("schijfgebruik.disk")}
              onChange={(e) => navigate(href({ root: e.target.value, path: "" }, view))}
            >
              {roots.length === 0 && <option value={at.root}>{t("common.loading")}</option>}
              {roots.map((r) => (
                <option key={r.id} value={r.id}>
                  {rootName(r)}
                </option>
              ))}
            </select>
          </div>
          <nav className="du-path" aria-label={t("schijfgebruik.path")}>
            <Link to={href({ root: at.root, path: "" }, view)}>{base || "/"}</Link>
            {parts.map((p, i) => (
              <span key={i}>
                <span className="muted"> / </span>
                <Link to={href({ root: at.root, path: parts.slice(0, i + 1).join("/") }, view)}>{p}</Link>
              </span>
            ))}
            {full && (
              <Button variant="link" onClick={() => void copy(full)}>
                {t("schijfgebruik.copyPath")}
              </Button>
            )}
          </nav>
        </>
      )}
      {view === "map" && <Folder at={at} onSeen={seen} />}
      {view === "files" && <Lists at={at} full={full} onSeen={seen} />}
      {view === "stats" && <Statistics at={at} full={full} onSeen={seen} />}
      {view === "search" && <Search at={at} full={full} onSeen={seen} />}
      {view === "disks" && <Disks />}
    </>
  );
}

// --- one folder -----------------------------------------------------------------------------------

/** Follows a folder on the server: asks again while something is being read, and starts reading
 * once when the folder was never read. `data` only changes when there is something new to show,
 * so the map is not drawn again every second. */
function useFolder(
  at: Where,
  order: Order<SortKey>,
  onSeen: (r: View) => void,
): {
  data: View | null;
  job: Job | null;
  problem: string;
  /** About to read a folder that was never read */
  starting: boolean;
  reload(): void;
  setData(change: (old: View | null) => View | null): void;
} {
  const [data, setData] = useState<View | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [problem, setProblem] = useState("");
  const [starting, setStarting] = useState(false);
  const [again, setAgain] = useState(0);
  const started = useRef("");
  const shown = useRef("");
  const last = useRef("");
  const { root, path } = at;
  const { key, desc } = order;

  useEffect(() => {
    const stop = new AbortController();
    let timer: number | undefined;
    const place = `${root}\n${path}`;
    if (last.current !== place) {
      // Another folder: what is on screen belongs to the previous one
      last.current = place;
      shown.current = "";
      setData(null);
      setJob(null);
    }
    const load = async (): Promise<void> => {
      try {
        const q = new URLSearchParams({ root, path, sort: key, desc: String(desc) });
        const r = await api.request<View>("GET", `${SERVER}?${q}`, undefined, { signal: stop.signal });
        if (stop.signal.aborted) return;
        setProblem("");
        setJob(r.job);
        onSeen(r);
        const fresh = r.state === "unread" && !r.job && !r.error && started.current !== place;
        setStarting(fresh);
        const now = `${place}\n${r.state}\n${r.read?.at ?? ""}\n${r.error}\n${key}\n${desc}`;
        if (now !== shown.current) {
          shown.current = now;
          setData(r);
        }
        if (r.state === "ready") started.current = "";
        if (fresh) {
          // Never read (or forgotten after an hour): read it now, once
          started.current = place;
          const begun = await api.request<{ job: Job }>(
            "POST",
            `${SERVER}/lees`,
            { root, path, cross: false },
            { signal: stop.signal },
          );
          if (stop.signal.aborted) return;
          setJob(begun.job);
          setStarting(false);
          timer = window.setTimeout(() => void load(), 400);
        } else if (r.job && (r.job.here || r.state !== "ready")) {
          timer = window.setTimeout(() => void load(), 1000);
        }
      } catch (e) {
        if (stop.signal.aborted) return;
        setStarting(false);
        setProblem(errorText(e));
      }
    };
    void load();
    return () => {
      stop.abort();
      window.clearTimeout(timer);
    };
  }, [root, path, key, desc, again, onSeen]);

  return { data, job, problem, starting, reload: useCallback(() => setAgain((n) => n + 1), []), setData };
}

function Progress({ job, onStop }: { job: Job; onStop(): void }): JSX.Element {
  return (
    <div className="du-progress" role="status">
      {!job.here && <p>{t("schijfgebruik.busyElsewhere", { path: job.full })}</p>}
      <p>
        <Spinner inline />{" "}
        {t("schijfgebruik.progress", {
          files: fmt.number(job.files),
          dirs: fmt.number(job.dirs),
          size: fmt.bytes(job.bytes),
          time: fmt.duration(job.seconds),
        })}{" "}
        <Button onClick={onStop}>{t("schijfgebruik.stop")}</Button>
      </p>
      {job.now && (
        <p className="muted du-now">
          <bdi>{job.now}</bdi>
        </p>
      )}
    </div>
  );
}

function Folder({ at, onSeen }: { at: Where; onSeen(r: View): void }): JSX.Element {
  const [order, setOrder] = useState<Order<SortKey>>({ key: "size", desc: true });
  const [cross, setCross] = useState(false);
  const [busy, setBusy] = useState(false);
  const { data, job, problem, starting, reload, setData } = useFolder(at, order, onSeen);
  const parts = at.path ? at.path.split("/") : [];
  const below = (names: string[]): Where => ({ root: at.root, path: [...parts, ...names].join("/") });

  const read = async (): Promise<void> => {
    try {
      await api.request("POST", `${SERVER}/lees`, { ...at, cross });
    } catch (e) {
      fail(e);
    }
    reload();
  };
  const stop = () => {
    api.request("POST", `${SERVER}/stop`).then(reload, fail);
  };
  const more = async (): Promise<void> => {
    if (!data?.items) return;
    setBusy(true);
    try {
      const q = new URLSearchParams({
        ...at,
        sort: order.key,
        desc: String(order.desc),
        offset: String(data.items.length),
      });
      const r = await api.request<View>("GET", `${SERVER}?${q}`);
      if (r.state === "ready" && r.read?.at === data.read?.at)
        setData((old) => (old?.items ? { ...old, items: [...old.items, ...(r.items ?? [])] } : old));
      else reload();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  if (problem) return <p role="alert">{problem}</p>;
  if (!data) return <Spinner />;
  const again = (
    <div className="du-bar">
      <Button onClick={() => void read()} disabled={!!job}>
        {t(data.state === "ready" ? "schijfgebruik.again" : "schijfgebruik.readThis")}
      </Button>
      <label className="du-check">
        <input type="checkbox" checked={cross} onChange={(e) => setCross(e.target.checked)} />{" "}
        {t("schijfgebruik.crossLabel")}
      </label>
    </div>
  );
  if (data.state !== "ready" || !data.folder || !data.items || !data.read) {
    return (
      <>
        {job && <Progress job={job} onStop={stop} />}
        {!job && starting && <Spinner />}
        {!job && data.error && <p role="alert">{t(`schijfgebruik.readError.${data.error}` as MessageKey)}</p>}
        {!job && !starting && again}
      </>
    );
  }

  const { folder, items, read: was } = data;
  const all = folder.size || 1;
  const blocks = data.map ?? [];
  const open = (u: Usage, trail: Usage[]) => {
    const names = [...trail.map((x) => x.name), ...(u.kind === "dir" ? [u.name] : [])];
    navigate(href(below(names)));
  };
  const rest = Math.max(0, folder.size - blocks.reduce((a, u) => a + u.size, 0));
  const unreadable = data.unreadable ?? [];
  const head = (id: SortKey, label: string, num = true) => (
    <SortHead id={id} order={order} onSort={setOrder} num={num}>
      {label}
    </SortHead>
  );

  return (
    <>
      {job?.here && <Progress job={job} onStop={stop} />}
      <p>
        <strong title={exact(folder.size)}>{t("schijfgebruik.onDiskSize", { size: fmt.bytes(folder.size) })}</strong>{" "}
        · <span title={exact(folder.bytes)}>{t("schijfgebruik.lengthSize", { size: fmt.bytes(folder.bytes) })}</span>{" "}
        · {t("schijfgebruik.files", { n: folder.files ?? 0 })} · {t("schijfgebruik.dirsN", { n: folder.dirs ?? 0 })}
        {data.disk && (
          <span className="muted">
            {" · "}
            {t("schijfgebruik.diskState", {
              used: fmt.bytes(data.disk.used),
              total: fmt.bytes(data.disk.total),
              free: fmt.bytes(data.disk.free),
            })}
          </span>
        )}
      </p>
      <p className="muted">
        {t("schijfgebruik.readAt", { when: fmt.dateTime(was.at), time: fmt.duration(was.seconds) })}
        {was.full !== data.full && ` · ${t("schijfgebruik.readWith", { path: was.full })}`}
        {was.source !== "disk" && ` · ${t("schijfgebruik.readFile", { host: was.host || "?" })}`}
      </p>
      {!was.complete && (
        <p role="status" className="du-note">
          {t(was.reason === "time" ? "schijfgebruik.incompleteTime" : "schijfgebruik.incompleteStopped")}
        </p>
      )}
      {folder.kind === "part" && was.complete && <p className="du-note">{t("schijfgebruik.partHere")}</p>}
      {folder.kind === "denied" && <p className="du-note">{t("schijfgebruik.deniedHere")}</p>}
      {folder.kind === "skipped" && <p className="du-note">{t("schijfgebruik.skippedHere")}</p>}
      {(folder.unread ?? 0) > 0 && folder.kind !== "denied" && (
        <details className="du-note">
          <summary>{t("schijfgebruik.unreadN", { n: folder.unread ?? 0 })}</summary>
          <ul>
            {unreadable.map((u) => (
              <li key={u.full}>
                <Link to={href(u)}>{u.full}</Link>
              </li>
            ))}
            {(folder.unread ?? 0) > unreadable.length && (
              <li className="muted">
                {t("schijfgebruik.unreadMore", { n: (folder.unread ?? 0) - unreadable.length })}
              </li>
            )}
          </ul>
        </details>
      )}
      {was.floor > 0 && <p className="muted">{t("schijfgebruik.folded", { size: fmt.bytes(was.floor) })}</p>}
      {was.cross && <p className="muted">{t("schijfgebruik.crossed")}</p>}
      {again}
      {folder.size > 0 && (
        <>
          <Treemap items={blocks} rest={rest} onOpen={open} />
          <Legend sizes={data.types} />
        </>
      )}
      {items.length === 0 && !data.more && <p className="muted">{t("schijfgebruik.empty")}</p>}
      {(items.length > 0 || data.more) && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                {head("name", t("schijfgebruik.name"), false)}
                {head("size", t("schijfgebruik.onDisk"))}
                <th className="num">{t("schijfgebruik.share")}</th>
                {head("bytes", t("schijfgebruik.size"))}
                {head("files", t("schijfgebruik.count"))}
                {head("dirs", t("schijfgebruik.dirs"))}
                {head("modified", t("schijfgebruik.modified"), false)}
                {head("owner", t("schijfgebruik.owner"), false)}
                <th>{t("schijfgebruik.mode")}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((u, i) => {
                const folderLike = u.kind !== "file" && u.kind !== "link" && u.kind !== "other";
                return (
                  <tr key={i}>
                    <td className="du-name">
                      {folderLike ? (
                        <Link to={href(below([u.name]))}>{u.name}/</Link>
                      ) : (
                        <span className={`du-file t-${typeOf(u.type)}`}>{u.name}</span>
                      )}
                      <Notes item={u} />
                    </td>
                    <td className="num" title={exact(u.size)}>
                      {fmt.bytes(u.size)}
                    </td>
                    <td className="num">{percent(u.size, all)}</td>
                    <td className="num" title={exact(u.bytes)}>
                      {fmt.bytes(u.bytes)}
                    </td>
                    <td className="num">{folderLike ? fmt.number(u.files ?? 0) : ""}</td>
                    <td className="num">{folderLike ? fmt.number(u.dirs ?? 0) : ""}</td>
                    <td>{when(u.modified)}</td>
                    <td>{u.owner && `${u.owner}${u.group ? `:${u.group}` : ""}`}</td>
                    <td className="du-mode">{u.mode}</td>
                  </tr>
                );
              })}
              {data.more && items.length >= (data.count ?? 0) && (
                <tr>
                  <td className="muted">{t("schijfgebruik.moreSmall", { n: data.more.count })}</td>
                  <td className="num" title={exact(data.more.size)}>
                    {fmt.bytes(data.more.size)}
                  </td>
                  <td className="num">{percent(data.more.size, all)}</td>
                  <td className="num" title={exact(data.more.bytes)}>
                    {fmt.bytes(data.more.bytes)}
                  </td>
                  <td colSpan={5} />
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
      {items.length < (data.count ?? 0) && (
        <Button busy={busy} onClick={() => void more()}>
          {t("schijfgebruik.more")}
        </Button>
      )}
    </>
  );
}

/** What is special about a row, in small print below its name. */
function Notes({ item: u }: { item: Item }): JSX.Element | null {
  const notes: string[] = [];
  if (u.kind === "mount") notes.push(t("schijfgebruik.mount"));
  else if (u.mount) notes.push(t("schijfgebruik.mountRead"));
  if (u.kind === "denied") notes.push(t("schijfgebruik.denied"));
  if (u.kind === "skipped") notes.push(t("schijfgebruik.kindSkipped"));
  if (u.kind === "part") notes.push(t("schijfgebruik.kindPart"));
  if (u.kind === "link") notes.push(t("schijfgebruik.kindLink"));
  if (u.kind === "other") notes.push(t("schijfgebruik.kindOther"));
  if (u.links > 1) notes.push(t("schijfgebruik.flagHard", { n: u.links }));
  if (u.flags.includes("sparse")) notes.push(t("schijfgebruik.flagSparse"));
  if (u.flags.includes("broken")) notes.push(t("schijfgebruik.flagBroken"));
  if ((u.unread ?? 0) > 0 && u.kind !== "denied") notes.push(t("schijfgebruik.unreadIn", { n: u.unread ?? 0 }));
  return notes.length ? <small className="muted">{notes.join(" · ")}</small> : null;
}

// --- what the other views share -------------------------------------------------------------------

interface Asked {
  at: Where;
  /** The whole path of the folder, once known */
  full: string;
  onSeen(r: View): void;
}

/** Asks something about the folder that is shown; `null` while loading. A folder that was never
 * read gives the error of the server ("not read yet"), with the way to the view that reads it. */
function useAsked<T>(url: string, at: Where, onSeen: (r: View) => void): { data: T | null; problem: string } {
  const [data, setData] = useState<T | null>(null);
  const [problem, setProblem] = useState("");
  const { root, path } = at;
  useEffect(() => {
    const stop = new AbortController();
    setData(null);
    setProblem("");
    // The roots and the full path, for the picker and the path above the view
    api
      .request<View>("GET", `${SERVER}?${new URLSearchParams({ root, path })}`, undefined, { signal: stop.signal })
      .then((r) => !stop.signal.aborted && onSeen(r))
      .catch(() => undefined);
    if (url)
      api.request<T>("GET", url, undefined, { signal: stop.signal }).then(
        (r) => !stop.signal.aborted && setData(r),
        (e) => !stop.signal.aborted && setProblem(errorText(e)),
      );
    return () => stop.abort();
  }, [url, root, path, onSeen]);
  return { data, problem };
}

function Problem({ text, at }: { text: string; at: Where }): JSX.Element {
  return (
    <p role="alert">
      {text} <Link to={href(at)}>{t("schijfgebruik.readThis")}</Link>
    </p>
  );
}

/** Over which read the numbers go, when that is more than the folder that is shown. */
function Scope({ of, full, at }: { of: Where & { full: string }; full: string; at: Where }): JSX.Element | null {
  if (!full || of.full === full) return null;
  const read = () => {
    api.request("POST", `${SERVER}/lees`, { ...at, cross: false }).then(() => navigate(href(at)), fail);
  };
  return (
    <p className="muted">
      {t("schijfgebruik.listOf", { path: of.full })}{" "}
      <Button variant="link" onClick={read}>
        {t("schijfgebruik.readOnlyThis")}
      </Button>
    </p>
  );
}

function FileRows({ items }: { items: Item[] }): JSX.Element {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>{t("schijfgebruik.name")}</th>
            <th className="num">{t("schijfgebruik.onDisk")}</th>
            <th className="num">{t("schijfgebruik.size")}</th>
            <th>{t("schijfgebruik.modified")}</th>
          </tr>
        </thead>
        <tbody>
          {items.map((f, i) => {
            const folderLike = f.kind !== "file" && f.kind !== "link" && f.kind !== "other";
            const inside = f.at && folderLike ? { root: f.at.root, path: [f.at.path, f.name].filter(Boolean).join("/") } : null;
            return (
              <tr key={i}>
                <td className="du-name">
                  {inside ? (
                    <Link to={href(inside)}>{f.name}/</Link>
                  ) : (
                    <span className={`du-file t-${typeOf(f.type)}`}>{f.name}</span>
                  )}
                  <small className="muted">{f.at ? <Link to={href(f.at)}>{f.folder}</Link> : f.folder}</small>
                  <Notes item={f} />
                </td>
                <td className="num" title={exact(f.size)}>
                  {fmt.bytes(f.size)}
                </td>
                <td className="num" title={exact(f.bytes)}>
                  {fmt.bytes(f.bytes)}
                </td>
                <td>{when(f.modified)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

// --- the lists ------------------------------------------------------------------------------------

function Lists({ at, full, onSeen }: Asked): JSX.Element {
  const [kindParam, setKind] = useQueryParam("lijst");
  const kind = LISTS.find((x) => x === kindParam) ?? "largest";
  const { data, problem } = useAsked<{ of: Where & { full: string }; items: Item[] }>(
    `${SERVER}/lijst?${new URLSearchParams({ ...at, soort: kind })}`,
    at,
    onSeen,
  );
  return (
    <>
      <div className="du-bar">
        <select
          value={kind}
          aria-label={t("schijfgebruik.listLabel")}
          onChange={(e) => setKind(e.target.value === "largest" ? null : e.target.value)}
        >
          {LISTS.map((x) => (
            <option key={x} value={x}>
              {t(`schijfgebruik.lists.${x}`)}
            </option>
          ))}
        </select>
      </div>
      {problem && <Problem text={problem} at={at} />}
      {!data && !problem && <Spinner />}
      {data && (
        <>
          <Scope of={data.of} full={full} at={at} />
          {data.items.length === 0 ? <p className="muted">{t("schijfgebruik.empty")}</p> : <FileRows items={data.items} />}
        </>
      )}
    </>
  );
}

// --- the statistics -------------------------------------------------------------------------------

interface Stats {
  of: Where & { full: string };
  extensions: { key: string; files: number; bytes: number; size: number }[];
  extension_count: number;
  years: { key: string; files: number; size: number }[];
  months: { key: string; files: number; size: number }[];
  sizes: { from: number; to: number | null; files: number; size: number }[];
  counts: Record<"files" | "dirs" | "links" | "special" | "hard" | "empty" | "unread", number>;
}

/** How many extensions the list shows before "show all" */
const EXTENSIONS = 25;

function Statistics({ at, full, onSeen }: Asked): JSX.Element {
  const [year, setYear] = useState("");
  const [allExtensions, setAllExtensions] = useState(false);
  const { data, problem } = useAsked<Stats>(`${SERVER}/statistiek?${new URLSearchParams({ ...at })}`, at, onSeen);
  if (problem) return <Problem text={problem} at={at} />;
  if (!data) return <Spinner />;
  const all = data.extensions.reduce((a, x) => a + x.size, 0) || 1;
  const ranges = new Map(data.sizes.map((s) => [String(s.from), s.to]));
  return (
    <>
      <Scope of={data.of} full={full} at={at} />
      <dl className="du-counts">
        {(["files", "dirs", "links", "special", "hard", "empty", "unread"] as const).map((k) => (
          <div key={k}>
            <dt>{t(`schijfgebruik.counts.${k}`)}</dt>
            <dd>{fmt.number(data.counts[k])}</dd>
          </div>
        ))}
      </dl>
      <div className="du-overview">
        <section>
          <h2>{t("schijfgebruik.perExtension")}</h2>
          {allExtensions && data.extension_count > data.extensions.length && (
            <p className="muted">
              {t("schijfgebruik.extensionsShown", { shown: data.extensions.length, n: data.extension_count })}
            </p>
          )}
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>{t("schijfgebruik.extension")}</th>
                  <th className="num">{t("schijfgebruik.onDisk")}</th>
                  <th className="num">{t("schijfgebruik.share")}</th>
                  <th className="num">{t("schijfgebruik.count")}</th>
                </tr>
              </thead>
              <tbody>
                {(allExtensions ? data.extensions : data.extensions.slice(0, EXTENSIONS)).map((x) => (
                  <tr key={x.key}>
                    <td>
                      {x.key && x.key !== "*" ? (
                        <Link
                          to={`${href(at, "search")}&${new URLSearchParams({ q: `*.${x.key}`, hoe: "glob", wat: "files" })}`}
                        >
                          .{x.key}
                        </Link>
                      ) : (
                        t(x.key ? "schijfgebruik.otherExtensions" : "schijfgebruik.noExtension")
                      )}
                    </td>
                    <td className="num" title={exact(x.size)}>
                      {fmt.bytes(x.size)}
                    </td>
                    <td className="num">{percent(x.size, all)}</td>
                    <td className="num">{fmt.number(x.files)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data.extensions.length > EXTENSIONS && (
            <p>
              <Button variant="link" onClick={() => setAllExtensions((x) => !x)}>
                {allExtensions
                  ? t("schijfgebruik.showFewer")
                  : t("schijfgebruik.showAll", { n: Math.min(data.extension_count, data.extensions.length) })}
              </Button>
            </p>
          )}
        </section>
        <div>
          <Bars title={t("schijfgebruik.perYear")} groups={[...data.years].reverse()} name={(k) => k}>
            <div className="du-bar">
              <select value={year} aria-label={t("schijfgebruik.perMonthOf")} onChange={(e) => setYear(e.target.value)}>
                <option value="">{t("schijfgebruik.perMonthOf")}</option>
                {[...data.years].reverse().map((y) => (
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
            />
          )}
          <Bars
            title={t("schijfgebruik.perSize")}
            groups={data.sizes.map((s) => ({ key: String(s.from), size: s.size, files: s.files }))}
            name={(k) => sizeRange(Number(k), ranges.get(k))}
            by="files"
          >
            <p className="muted">{t("schijfgebruik.perSizeHint")}</p>
          </Bars>
        </div>
      </div>
    </>
  );
}

// --- searching ------------------------------------------------------------------------------------

function Search({ at, full, onSeen }: Asked): JSX.Element {
  const [q, setQ] = useQueryParam("q");
  const [modeParam, setMode] = useQueryParam("hoe");
  const [whatParam, setWhat] = useQueryParam("wat");
  const mode = MODES.find((x) => x === modeParam) ?? "contains";
  const what = WHAT.find((x) => x === whatParam) ?? "all";
  const [text, setText] = useState(q ?? "");
  useEffect(() => setText(q ?? ""), [q]);
  const { data, problem } = useAsked<{ items: Item[]; count: number; whole: boolean; floor: number }>(
    q ? `${SERVER}/zoeken?${new URLSearchParams({ ...at, q, mode, wat: what })}` : "",
    at,
    onSeen,
  );
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setQ(text.trim() || null);
  };
  return (
    <>
      <form className="du-bar" onSubmit={submit} role="search">
        <input
          type="search"
          value={text}
          maxLength={200}
          onChange={(e) => setText(e.target.value)}
          aria-label={t("schijfgebruik.searchLabel")}
          placeholder={t("schijfgebruik.searchPlaceholder")}
        />
        <select
          value={mode}
          aria-label={t("schijfgebruik.searchMode")}
          onChange={(e) => setMode(e.target.value === "contains" ? null : e.target.value, { replace: true })}
        >
          {MODES.map((x) => (
            <option key={x} value={x}>
              {t(`schijfgebruik.searchModes.${x}`)}
            </option>
          ))}
        </select>
        <select
          value={what}
          aria-label={t("schijfgebruik.searchWhatLabel")}
          onChange={(e) => setWhat(e.target.value === "all" ? null : e.target.value, { replace: true })}
        >
          {WHAT.map((x) => (
            <option key={x} value={x}>
              {t(`schijfgebruik.searchWhat.${x}`)}
            </option>
          ))}
        </select>
        <Button type="submit" variant="primary">
          {t("schijfgebruik.searchGo")}
        </Button>
      </form>
      {full && <p className="muted">{t("schijfgebruik.searchIn", { path: full })}</p>}
      {problem && <Problem text={problem} at={at} />}
      {q && !data && !problem && <Spinner />}
      {q && data && (
        <>
          <p role="status">
            {data.count > data.items.length
              ? t("schijfgebruik.foundTop", { shown: data.items.length, n: fmt.number(data.count) })
              : data.count
                ? t("schijfgebruik.found", { n: data.count })
                : t("schijfgebruik.nothingFound")}
            {!data.whole && ` ${t("schijfgebruik.searchPartial")}`}
          </p>
          {data.floor > 0 && (
            <p className="muted">{t("schijfgebruik.searchFolded", { size: fmt.bytes(data.floor) })}</p>
          )}
          {data.items.length > 0 && <FileRows items={data.items} />}
        </>
      )}
    </>
  );
}

// --- the disks, and the scan files of other servers ----------------------------------------------

interface Disk {
  path: string;
  device: string;
  type: string;
  read_only: boolean;
  total: number;
  used: number;
  free: number;
  at: Where | null;
}
interface ScanFile {
  id: string;
  name: string;
  host: string;
  path: string;
  bytes: number;
  added: string;
}

function Disks(): JSX.Element {
  const [disks, setDisks] = useState<Disk[] | null>(null);
  const [scans, setScans] = useState<{ items: ScanFile[]; max: number } | null>(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const file = useRef<HTMLInputElement>(null);

  const load = useCallback(() => {
    api.request<{ items: ScanFile[]; max: number }>("GET", `${SERVER}/scans`).then(setScans, fail);
  }, []);
  useEffect(() => {
    api.request<{ disks: Disk[] }>("GET", `${SERVER}/schijven`).then((r) => setDisks(r.disks), fail);
    load();
  }, [load]);

  const script = async (): Promise<void> => {
    try {
      const url = URL.createObjectURL(await (await api.rawRequest(`${SERVER}/script`)).blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = "hcx-diskscan.py";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (e) {
      fail(e);
    }
  };
  const add = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    const chosen = file.current?.files?.[0];
    if (!chosen) return;
    setBusy(true);
    try {
      const res = await api.rawRequest(`${SERVER}/scans?${new URLSearchParams({ name: name.trim() })}`, {
        method: "POST",
        body: chosen,
        headers: { "Content-Type": "application/octet-stream" },
      });
      const made = (await res.json()) as { root: string };
      toast(t("schijfgebruik.scanAdded"));
      navigate(href({ root: made.root, path: "" }));
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  };
  const remove = async (s: ScanFile): Promise<void> => {
    const ok = await confirm({
      title: t("schijfgebruik.scanRemove"),
      message: t("schijfgebruik.scanRemoveText", { name: s.name }),
      confirm: t("schijfgebruik.scanRemove"),
      danger: true,
    });
    if (!ok) return;
    try {
      await api.request("DELETE", `${SERVER}/scans/${s.id}`);
      toast(t("schijfgebruik.scanRemoved"));
    } catch (e) {
      fail(e);
    }
    load();
  };

  return (
    <>
      <h2>{t("schijfgebruik.disksTitle")}</h2>
      {!disks && <Spinner />}
      {disks && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>{t("schijfgebruik.folder")}</th>
                <th>{t("schijfgebruik.device")}</th>
                <th className="num">{t("schijfgebruik.used")}</th>
                <th className="num">{t("schijfgebruik.free")}</th>
                <th className="num">{t("schijfgebruik.capacity")}</th>
              </tr>
            </thead>
            <tbody>
              {disks.map((d) => (
                <tr key={d.path}>
                  <td className="du-name">
                    {d.at ? <Link to={href(d.at)}>{d.path}</Link> : d.path}
                    {!d.at && <small className="muted">{t("schijfgebruik.notReachable")}</small>}
                  </td>
                  <td className="du-name">
                    {d.device}
                    <small className="muted">
                      {d.type}
                      {d.read_only && ` · ${t("schijfgebruik.readOnly")}`}
                    </small>
                  </td>
                  <td className="num" title={exact(d.used)}>
                    {fmt.bytes(d.used)} · {percent(d.used, d.total)}
                    <span className="du-meter">
                      <span
                        className={`du-track ${d.used / d.total > 0.9 && !d.read_only ? "du-full" : "t-image"}`}
                        style={{ width: `${Math.min(100, Math.max(0.5, (d.used / d.total) * 100))}%` }}
                      />
                    </span>
                  </td>
                  <td className="num" title={exact(d.free)}>
                    {fmt.bytes(d.free)}
                  </td>
                  <td className="num" title={exact(d.total)}>
                    {fmt.bytes(d.total)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="muted">{t("schijfgebruik.disksHint")}</p>

      <h2>{t("schijfgebruik.otherTitle")}</h2>
      <p>{t("schijfgebruik.otherIntro")}</p>
      <ol className="du-steps">
        <li>
          {t("schijfgebruik.otherStep1")}{" "}
          <Button onClick={() => void script()}>{t("schijfgebruik.script")}</Button>
        </li>
        <li>
          {t("schijfgebruik.otherStep2")} <code>{t("schijfgebruik.otherCommand")}</code>
        </li>
        <li>
          {t("schijfgebruik.otherStep3")}
          <form className="du-bar" onSubmit={(e) => void add(e)}>
            <input ref={file} type="file" required aria-label={t("schijfgebruik.scanFile")} />
            <input
              type="text"
              value={name}
              maxLength={200}
              onChange={(e) => setName(e.target.value)}
              aria-label={t("schijfgebruik.scanName")}
              placeholder={t("schijfgebruik.scanName")}
            />
            <Button type="submit" variant="primary" busy={busy}>
              {t("schijfgebruik.scanAdd")}
            </Button>
          </form>
        </li>
      </ol>
      <h3>{t("schijfgebruik.scanFiles")}</h3>
      {!scans && <Spinner />}
      {scans?.items.length === 0 && <p className="muted">{t("schijfgebruik.scanNone")}</p>}
      {!!scans?.items.length && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>{t("schijfgebruik.name")}</th>
                <th>{t("schijfgebruik.folder")}</th>
                <th className="num">{t("schijfgebruik.size")}</th>
                <th>{t("schijfgebruik.scanAddedAt")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {scans.items.map((s) => (
                <tr key={s.id}>
                  <td className="du-name">
                    <Link to={href({ root: `s-${s.id}`, path: "" })}>{s.name}</Link>
                    {s.host && s.host !== s.name && <small className="muted">{s.host}</small>}
                  </td>
                  <td className="du-name">{s.path}</td>
                  <td className="num">{fmt.bytes(s.bytes)}</td>
                  <td>{fmt.dateTime(s.added)}</td>
                  <td className="num">
                    <Button onClick={() => void remove(s)}>{t("schijfgebruik.scanRemove")}</Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {scans && <p className="muted">{t("schijfgebruik.scanMax", { max: scans.max })}</p>}
    </>
  );
}
