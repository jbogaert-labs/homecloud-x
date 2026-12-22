// /bladwijzers (plugin bladwijzers, docs/bladwijzers.md): links in folders and with tags, with a
// readable copy of each page. /bladwijzers/<id> is that copy. A chunk of its own, only loaded
// when the plugin is on.

import { type FormEvent, type JSX, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
import { useReloadOn } from "../events";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { navigate, type RouteProps } from "../router";
import { ToolsTabs } from "../tools/ToolsTabs";
import { Button, IconButton } from "../ui/Button";
import { confirm, prompt } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { hostOf, safeUrl } from "../websites/util";
import "./bookmarks.css";
import { EditDialog, FolderDialog, FolderOptions, ShareDialog, ToolsDialog } from "./dialogs";
import {
  API,
  type Bookmark,
  errorKey,
  type Folder,
  fromHash,
  listQuery,
  type Overview,
  parseTags,
  tree,
  type View,
} from "./util";

const fail = (e: unknown) => toast(errorText(e), { kind: "error" });

type Open =
  | { kind: "edit"; bookmark: Bookmark | null; url?: string; title?: string }
  | { kind: "folder"; folder: Folder | null }
  | { kind: "share"; folder: Folder }
  | { kind: "move" }
  | { kind: "tools" };

export default function BookmarksPage({ params }: RouteProps): JSX.Element {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [items, setItems] = useState<Bookmark[] | null>(null);
  const [total, setTotal] = useState(0);
  const [more, setMore] = useState(false);
  const [view, setView] = useState<View>({ kind: "all" });
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState("new");
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set());
  const [open, setOpen] = useState<Open | null>(null);
  const shown = useRef(0);
  const asked = useRef(0);

  const loadOverview = useCallback(() => {
    api.request<Overview>("GET", `${API}/mappen`).then(setOverview, fail);
  }, []);

  // Only the answer to the last question counts: typing fast must not show an older result
  const load = useCallback(
    async (offset: number) => {
      const mine = ++asked.current;
      try {
        const r = await api.request<{ items: Bookmark[]; total: number; more: boolean }>(
          "GET",
          `${API}?${listQuery(view, search, sort, offset)}`,
        );
        if (mine !== asked.current) return;
        setItems((old) => {
          const have = offset ? (old ?? []) : [];
          const ids = new Set(have.map((b) => b.id));
          const all = [...have, ...r.items.filter((b) => !ids.has(b.id))];
          shown.current = all.length;
          return all;
        });
        setTotal(r.total);
        setMore(r.more);
      } catch (e) {
        if (mine === asked.current) fail(e);
      }
    },
    [view, search, sort],
  );

  useEffect(loadOverview, [loadOverview]);
  useEffect(() => {
    setChosen(new Set());
    void load(0);
  }, [load]);
  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(q), 250);
    return () => window.clearTimeout(timer);
  }, [q]);
  const reload = useCallback(() => {
    loadOverview();
    void load(0);
  }, [loadOverview, load]);
  useReloadOn((e) => e.type === "bladwijzers", reload, 400);

  // From the button in the bookmarks bar: open the form with that page filled in
  useEffect(() => {
    const page = fromHash(window.location.hash);
    if (!page) return;
    navigate("/bladwijzers", { replace: true });
    setOpen({ kind: "edit", bookmark: null, ...page });
  }, []);

  const folders = useMemo(() => overview?.folders ?? [], [overview]);
  const current = view.kind === "folder" ? (folders.find((f) => f.id === view.id) ?? null) : null;

  // The folder is gone (deleted, or no longer shared): back to everything
  useEffect(() => {
    if (overview && view.kind === "folder" && !current) setView({ kind: "all" });
  }, [overview, view, current]);

  async function bulk(action: string, rest: Record<string, unknown> = {}, ids = [...chosen]): Promise<void> {
    try {
      const r = await api.request<{ done: number }>("POST", `${API}/bulk`, { ids, action, ...rest });
      toast(t("bladwijzers.done", { n: r.done }));
      setChosen(new Set());
      reload();
    } catch (e) {
      fail(e);
    }
  }

  async function remove(ids: string[]): Promise<void> {
    const ok = await confirm({
      title: t("bladwijzers.remove"),
      message: t("bladwijzers.removeText", { n: ids.length }),
      confirm: t("bladwijzers.remove"),
      danger: true,
    });
    if (ok) await bulk("delete", {}, ids);
  }

  async function askTags(action: "tag" | "untag"): Promise<void> {
    const title = t(action === "tag" ? "bladwijzers.addTags" : "bladwijzers.removeTags");
    const text = await prompt({
      title,
      label: `${t("bladwijzers.tags")} (${t("bladwijzers.tagsHint")})`,
      confirm: title,
    });
    const tags = parseTags(text ?? "");
    if (tags.length) await bulk(action, { tags });
  }

  const dialogs = (
    <>
      {open?.kind === "edit" && (
        <EditDialog
          bookmark={open.bookmark}
          url={open.url}
          title={open.title}
          folders={folders}
          folderId={current?.can_edit ? current.id : null}
          tags={overview?.tags ?? []}
          onClose={() => setOpen(null)}
          onSaved={() => {
            setOpen(null);
            reload();
          }}
        />
      )}
      {open?.kind === "folder" && (
        <FolderDialog
          folder={open.folder}
          parentId={!open.folder && current?.can_edit ? current.id : null}
          folders={folders}
          onClose={() => setOpen(null)}
          onSaved={() => {
            setOpen(null);
            reload();
          }}
        />
      )}
      {open?.kind === "share" && (
        <ShareDialog folder={open.folder} onClose={() => setOpen(null)} onChanged={loadOverview} />
      )}
      {open?.kind === "tools" && <ToolsDialog onClose={() => setOpen(null)} onImported={reload} />}
    </>
  );

  if (params.id) {
    return (
      <>
        <Reader key={params.id} id={params.id} onEdit={(bookmark) => setOpen({ kind: "edit", bookmark })} />
        {dialogs}
      </>
    );
  }

  const sameView = (v: View) => v.kind === view.kind && ("id" in v ? "id" in view && v.id === view.id : true);
  const viewButton = (
    v: View,
    label: string,
    count: number,
    extra?: { depth?: number; color?: string; note?: string },
  ) => (
    <button
      type="button"
      className={sameView(v) ? "bm-view current" : "bm-view"}
      aria-pressed={sameView(v)}
      style={extra?.depth ? { paddingInlineStart: `${0.6 + Math.min(extra.depth, 6) * 0.9}rem` } : undefined}
      onClick={() => setView(v)}
    >
      {extra?.color && <span className="bm-dot" style={{ background: extra.color }} />}
      <span className="bm-view-name">
        {label}
        {extra?.note && <small className="muted"> {extra.note}</small>}
      </span>
      <span className="muted">{fmt.number(count)}</span>
    </button>
  );
  const editable = (items ?? []).filter((b) => b.can_edit);

  return (
    <main className="bm-page">
      <PageTitle
        actions={
          <>
            <Button onClick={() => setOpen({ kind: "folder", folder: null })}>{t("bladwijzers.newFolder")}</Button>{" "}
            <Button onClick={() => setOpen({ kind: "tools" })}>{t("bladwijzers.tools")}</Button>
          </>
        }
      >
        {t("bladwijzers.title")}
      </PageTitle>
      <ToolsTabs current="bookmarks" />
      <QuickAdd
        folderId={current?.can_edit ? current.id : null}
        onAdded={reload}
        onDetails={(url) => setOpen({ kind: "edit", bookmark: null, url })}
      />
      <div className="bm-box">
        <nav className="bm-side" aria-label={t("bladwijzers.folders")}>
          {viewButton({ kind: "all" }, t("bladwijzers.all"), overview?.total ?? 0)}
          {viewButton({ kind: "pinned" }, t("bladwijzers.pinned"), overview?.pinned ?? 0)}
          {viewButton({ kind: "unsorted" }, t("bladwijzers.unsorted"), overview?.unsorted ?? 0)}
          {!!overview?.broken && viewButton({ kind: "broken" }, t("bladwijzers.broken"), overview.broken)}
          {folders.length > 0 && <h2>{t("bladwijzers.folders")}</h2>}
          {tree(folders).map(({ folder, depth }) => (
            <div key={folder.id}>
              {viewButton({ kind: "folder", id: folder.id }, folder.name, folder.count, {
                depth,
                color: folder.color,
                note: folder.owner && depth === 0 ? t("bladwijzers.sharedBy", { name: folder.owner }) : undefined,
              })}
            </div>
          ))}
          {!!overview?.tags.length && (
            <>
              <h2>{t("bladwijzers.tags")}</h2>
              <div className="bm-tags">
                {overview.tags.map((x) => (
                  <button
                    type="button"
                    key={x.name}
                    className={sameView({ kind: "tag", id: x.name }) ? "bm-tag current" : "bm-tag"}
                    aria-pressed={sameView({ kind: "tag", id: x.name })}
                    onClick={() =>
                      setView(sameView({ kind: "tag", id: x.name }) ? { kind: "all" } : { kind: "tag", id: x.name })
                    }
                  >
                    {x.name} <span className="muted">{x.count}</span>
                  </button>
                ))}
              </div>
            </>
          )}
        </nav>
        <section className="bm-main">
          {current && (
            <FolderBar
              folder={current}
              onEdit={() => setOpen({ kind: "folder", folder: current })}
              onShare={() => setOpen({ kind: "share", folder: current })}
              onGone={() => {
                setView({ kind: "all" });
                loadOverview();
              }}
            />
          )}
          <div className="bm-bar">
            <input
              type="search"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder={t("bladwijzers.search")}
              aria-label={t("bladwijzers.search")}
            />
            <select value={sort} onChange={(e) => setSort(e.target.value)} aria-label={t("bladwijzers.sort")}>
              <option value="new">{t("bladwijzers.sortNew")}</option>
              <option value="old">{t("bladwijzers.sortOld")}</option>
              <option value="title">{t("bladwijzers.sortTitle")}</option>
            </select>
          </div>
          {items && total > 0 && (
            <div className="bm-bar">
              {editable.length > 0 && (
                <input
                  type="checkbox"
                  aria-label={t("bladwijzers.selectAll")}
                  title={t("bladwijzers.selectAll")}
                  checked={chosen.size > 0 && editable.every((b) => chosen.has(b.id))}
                  onChange={(e) => setChosen(new Set(e.target.checked ? editable.slice(0, 500).map((b) => b.id) : []))}
                />
              )}
              {chosen.size === 0 ? (
                <span className="muted">{t("bladwijzers.count", { n: total })}</span>
              ) : (
                <>
                  <strong>{t("bladwijzers.selected", { n: chosen.size })}</strong>
                  <Button onClick={() => setOpen(open?.kind === "move" ? null : { kind: "move" })}>
                    {t("bladwijzers.move")}
                  </Button>
                  <Button onClick={() => void askTags("tag")}>{t("bladwijzers.addTags")}</Button>
                  <Button onClick={() => void askTags("untag")}>{t("bladwijzers.removeTags")}</Button>
                  <Button onClick={() => void bulk("refresh")}>{t("bladwijzers.refresh")}</Button>
                  <Button variant="danger" onClick={() => void remove([...chosen])}>
                    {t("bladwijzers.remove")}
                  </Button>
                  <Button onClick={() => setChosen(new Set())}>{t("bladwijzers.clear")}</Button>
                  {open?.kind === "move" && (
                    <select
                      aria-label={t("bladwijzers.moveTo")}
                      value="?"
                      onChange={(e) => {
                        setOpen(null);
                        void bulk("move", { folder_id: e.target.value || null });
                      }}
                    >
                      <option value="?" disabled>
                        {t("bladwijzers.moveTo")}
                      </option>
                      <FolderOptions folders={folders} none={t("bladwijzers.unsorted")} />
                    </select>
                  )}
                </>
              )}
            </div>
          )}
          {items === null && <Spinner />}
          {items?.length === 0 &&
            (overview?.total ? (
              <p className="muted">{t("bladwijzers.noResults")}</p>
            ) : (
              <EmptyState icon="star" title={t("bladwijzers.title")}>
                {t("bladwijzers.empty")}
              </EmptyState>
            ))}
          <ul className="bm-list">
            {items?.map((b) => (
              <Row
                key={b.id}
                b={b}
                folder={
                  view.kind === "folder" && view.id === b.folder_id
                    ? null
                    : (folders.find((f) => f.id === b.folder_id) ?? null)
                }
                chosen={chosen.has(b.id)}
                onChoose={(on) =>
                  setChosen((old) => {
                    const next = new Set(old);
                    if (on) next.add(b.id);
                    else next.delete(b.id);
                    return next;
                  })
                }
                onTag={(tag) => setView({ kind: "tag", id: tag })}
                onEdit={() => setOpen({ kind: "edit", bookmark: b })}
                onPin={() => void api.request("PATCH", `${API}/${b.id}`, { pinned: !b.pinned }).then(reload, fail)}
                onRemove={() => void remove([b.id])}
              />
            ))}
          </ul>
          {more && <Button onClick={() => void load(shown.current)}>{t("bladwijzers.more")}</Button>}
        </section>
      </div>
      {dialogs}
    </main>
  );
}

function QuickAdd({
  folderId,
  onAdded,
  onDetails,
}: {
  folderId: string | null;
  onAdded(): void;
  onDetails(url: string): void;
}): JSX.Element {
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent): Promise<void> {
    e.preventDefault();
    if (!url.trim()) return;
    setBusy(true);
    try {
      await api.request("POST", API, { url: url.trim(), folder_id: folderId });
      setUrl("");
      toast(t("bladwijzers.added"));
      onAdded();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="bm-bar" onSubmit={(e) => void submit(e)}>
      <input
        inputMode="url"
        value={url}
        onChange={(e) => setUrl(e.target.value)}
        placeholder={t("bladwijzers.addUrl")}
        aria-label={t("bladwijzers.addUrl")}
        autoComplete="off"
      />
      <Button type="submit" variant="primary" busy={busy}>
        {t("bladwijzers.add")}
      </Button>
      <Button
        onClick={() => {
          onDetails(url.trim());
          setUrl("");
        }}
      >
        {t("bladwijzers.details")}
      </Button>
    </form>
  );
}

function FolderBar({
  folder,
  onEdit,
  onShare,
  onGone,
}: {
  folder: Folder;
  onEdit(): void;
  onShare(): void;
  onGone(): void;
}): JSX.Element {
  const me = useCurrentUser();

  async function leave(): Promise<void> {
    const ok = await confirm({
      title: t("bladwijzers.leave"),
      message: t("bladwijzers.leaveText"),
      confirm: t("bladwijzers.leave"),
      danger: true,
    });
    if (!ok) return;
    try {
      await api.request("DELETE", `${API}/mappen/${folder.id}/leden/${me?.id ?? ""}`);
      onGone();
    } catch (e) {
      fail(e);
    }
  }

  async function drop(withLinks: boolean): Promise<void> {
    const ok = await confirm({
      title: t("bladwijzers.deleteFolder"),
      message: withLinks
        ? t("bladwijzers.deleteWithLinksText", { name: folder.name })
        : t("bladwijzers.deleteFolderText"),
      confirm: t(withLinks ? "bladwijzers.deleteWithLinks" : "bladwijzers.deleteFolder"),
      danger: true,
    });
    if (!ok) return;
    try {
      await api.request("DELETE", `${API}/mappen/${folder.id}${withLinks ? "?met_inhoud=true" : ""}`);
      onGone();
    } catch (e) {
      fail(e);
    }
  }

  return (
    <div className="bm-bar">
      <h2 className="bm-folder">{folder.name}</h2>
      {folder.shared && <span className="bm-badge">{t("bladwijzers.shared")}</span>}
      {folder.public && <span className="bm-badge">{t("bladwijzers.public")}</span>}
      {folder.own ? (
        <>
          <Button onClick={onEdit}>{t("bladwijzers.edit")}</Button>
          <Button onClick={onShare}>{t("bladwijzers.share")}</Button>
          <Button onClick={() => void drop(false)}>{t("bladwijzers.deleteFolder")}</Button>
          <Button variant="danger" onClick={() => void drop(true)}>
            {t("bladwijzers.deleteWithLinks")}
          </Button>
        </>
      ) : (
        folder.parent_id === null && <Button onClick={() => void leave()}>{t("bladwijzers.leave")}</Button>
      )}
    </div>
  );
}

function Row({
  b,
  folder,
  chosen,
  onChoose,
  onTag,
  onEdit,
  onPin,
  onRemove,
}: {
  b: Bookmark;
  folder: Folder | null;
  chosen: boolean;
  onChoose(on: boolean): void;
  onTag(tag: string): void;
  onEdit(): void;
  onPin(): void;
  onRemove(): void;
}): JSX.Element {
  const link = safeUrl(b.url);
  const title = b.title || hostOf(b.url);
  return (
    <li className={chosen ? "bm-row chosen" : "bm-row"}>
      {b.can_edit && (
        <input
          type="checkbox"
          checked={chosen}
          onChange={(e) => onChoose(e.target.checked)}
          aria-label={t("bladwijzers.select", { title })}
        />
      )}
      <div className="bm-text">
        <span className="bm-title">
          {b.pinned && <Icon name="star" size={16} />}
          {link ? (
            <a href={link} target="_blank" rel="noopener noreferrer">
              {title}
            </a>
          ) : (
            title
          )}
        </span>
        <small className="muted">
          {hostOf(b.url)}
          {folder && ` · ${folder.name}`}
          {` · ${fmt.date(b.created_at)}`}
          {b.error && ` · ${t(errorKey(b.error))}`}
        </small>
        {b.note && <p className="bm-note">{b.note}</p>}
        {b.tags.length > 0 && (
          <span className="bm-tags">
            {b.tags.map((tag) => (
              <button type="button" className="bm-tag" key={tag} onClick={() => onTag(tag)}>
                {tag}
              </button>
            ))}
          </span>
        )}
      </div>
      <div className="bm-actions">
        {b.saved_at && (
          <Link
            to={`/bladwijzers/${b.id}`}
            className="icon-button"
            aria-label={t("bladwijzers.read")}
            title={t("bladwijzers.read")}
          >
            <Icon name="book" size={20} />
          </Link>
        )}
        {b.can_edit && (
          <>
            <IconButton
              icon="star"
              pressed={b.pinned}
              label={t(b.pinned ? "bladwijzers.unpin" : "bladwijzers.pin")}
              onClick={onPin}
            />
            <IconButton icon="pen" label={t("bladwijzers.edit")} onClick={onEdit} />
            <IconButton icon="trash" label={t("bladwijzers.remove")} onClick={onRemove} />
          </>
        )}
      </div>
    </li>
  );
}

/** The saved copy: only text, so nothing of the page itself runs or loads here. */
function Reader({ id, onEdit }: { id: string; onEdit(b: Bookmark): void }): JSX.Element {
  const [b, setB] = useState<Bookmark | null>(null);
  const [problem, setProblem] = useState("");
  const load = useCallback(() => {
    api.request<Bookmark>("GET", `${API}/${id}`).then(setB, (e) => setProblem(errorText(e)));
  }, [id]);
  useEffect(load, [load]);
  useReloadOn((e) => e.type === "bladwijzers", load, 400);

  const link = b && safeUrl(b.url);
  return (
    <main className="bm-page">
      <p>
        <Link to="/bladwijzers">{t("bladwijzers.back")}</Link>
      </p>
      {problem && <p role="alert">{problem}</p>}
      {!b && !problem && <Spinner />}
      {b && (
        <article className="bm-reader">
          <PageTitle>{b.title || hostOf(b.url)}</PageTitle>
          <p className="muted">
            {hostOf(b.url)}
            {b.saved_at && ` · ${t("bladwijzers.savedAt", { at: fmt.dateTime(b.saved_at) })}`}
            {b.error && ` · ${t(errorKey(b.error))}`}
          </p>
          <div className="bm-bar">
            {link && (
              <a className="btn" href={link} target="_blank" rel="noopener noreferrer">
                {t("bladwijzers.open")}
              </a>
            )}
            {b.can_edit && (
              <>
                <Button onClick={() => onEdit(b)}>{t("bladwijzers.edit")}</Button>
                <Button
                  onClick={() =>
                    void api
                      .request("POST", `${API}/${id}/opnieuw`)
                      .then(() => toast(t("bladwijzers.refreshing")), fail)
                  }
                >
                  {t("bladwijzers.refresh")}
                </Button>
              </>
            )}
          </div>
          {b.note && <p className="bm-note">{b.note}</p>}
          {!b.blocks?.length && (
            <p className="muted">{t(b.checked_at ? "bladwijzers.readNone" : "bladwijzers.readWait")}</p>
          )}
          {b.blocks?.map((x, i) =>
            x.k === "h" ? (
              <h2 key={i}>{x.t}</h2>
            ) : x.k === "li" ? (
              <p key={i} className="bm-li">
                {x.t}
              </p>
            ) : x.k === "quote" ? (
              <blockquote key={i}>{x.t}</blockquote>
            ) : x.k === "pre" ? (
              <pre key={i}>{x.t}</pre>
            ) : (
              <p key={i}>{x.t}</p>
            ),
          )}
        </article>
      )}
    </main>
  );
}
