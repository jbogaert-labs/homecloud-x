// The dialogs of the bookmarks page: a link, a folder, sharing a folder, and import/export.

import { type FormEvent, type JSX, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { copyText, download } from "../scraper/api";
import { Button, IconButton } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";
import { API, type Bookmark, bookmarklet, type Folder, MAX_IMPORT, parseTags, tree, withBelow } from "./util";

const fail = (e: unknown) => toast(errorText(e), { kind: "error" });

/** The folders you may put something in, as options, indented like the tree. */
export function FolderOptions({ folders, none }: { folders: readonly Folder[]; none: string }): JSX.Element {
  return (
    <>
      <option value="">{none}</option>
      {tree(folders)
        .filter(({ folder }) => folder.can_edit)
        .map(({ folder, depth }) => (
          <option key={folder.id} value={folder.id}>
            {"\u00a0\u00a0".repeat(depth)}
            {folder.name}
          </option>
        ))}
    </>
  );
}

export function EditDialog({
  bookmark,
  url: startUrl = "",
  title: startTitle = "",
  folders,
  folderId,
  tags: known,
  onClose,
  onSaved,
}: {
  bookmark: Bookmark | null;
  url?: string;
  title?: string;
  folders: readonly Folder[];
  folderId: string | null;
  tags: { name: string }[];
  onClose(): void;
  onSaved(): void;
}): JSX.Element {
  const [url, setUrl] = useState(bookmark?.url ?? startUrl);
  const [title, setTitle] = useState(bookmark?.title ?? startTitle);
  const [note, setNote] = useState(bookmark?.note ?? "");
  const [tags, setTags] = useState(bookmark?.tags.join(", ") ?? "");
  const [folder, setFolder] = useState((bookmark ? bookmark.folder_id : folderId) ?? "");
  const [pinned, setPinned] = useState(bookmark?.pinned ?? false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const have = parseTags(tags);
  const suggestions = known.filter((x) => !have.some((y) => y.toLowerCase() === x.name.toLowerCase())).slice(0, 12);

  async function save(e: FormEvent): Promise<void> {
    e.preventDefault();
    setBusy(true);
    setError("");
    const body: Record<string, unknown> = { url: url.trim(), title: title.trim(), note, tags: have, pinned };
    if (!bookmark || folder !== (bookmark.folder_id ?? "")) body.folder_id = folder || null;
    try {
      await api.request(bookmark ? "PATCH" : "POST", bookmark ? `${API}/${bookmark.id}` : API, body);
      if (!bookmark) toast(t("bladwijzers.added"));
      onSaved();
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <Dialog title={t(bookmark ? "bladwijzers.edit" : "bladwijzers.addTitle")} onClose={onClose}>
      <form className="stack" onSubmit={(e) => void save(e)}>
        <Field label={t("bladwijzers.url")} error={error}>
          {(p) => (
            <input
              {...p}
              inputMode="url"
              required
              maxLength={2000}
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              data-autofocus={url ? undefined : ""}
            />
          )}
        </Field>
        <Field label={t("bladwijzers.name")} hint={t("bladwijzers.nameHint")}>
          {(p) => <input {...p} maxLength={300} value={title} onChange={(e) => setTitle(e.target.value)} />}
        </Field>
        <Field label={t("bladwijzers.folder")}>
          {(p) => (
            <select {...p} value={folder} onChange={(e) => setFolder(e.target.value)}>
              <FolderOptions folders={folders} none={t("bladwijzers.unsorted")} />
            </select>
          )}
        </Field>
        <Field label={t("bladwijzers.tags")} hint={t("bladwijzers.tagsHint")}>
          {(p) => <input {...p} value={tags} onChange={(e) => setTags(e.target.value)} autoComplete="off" />}
        </Field>
        {suggestions.length > 0 && (
          <div className="bm-tags">
            {suggestions.map((x) => (
              <button
                type="button"
                className="bm-tag"
                key={x.name}
                onClick={() => setTags([...have, x.name].join(", "))}
              >
                + {x.name}
              </button>
            ))}
          </div>
        )}
        <Field label={t("bladwijzers.note")}>
          {(p) => (
            <textarea {...p} rows={4} maxLength={10_000} value={note} onChange={(e) => setNote(e.target.value)} />
          )}
        </Field>
        <label className="check">
          <input type="checkbox" checked={pinned} onChange={(e) => setPinned(e.target.checked)} />{" "}
          {t("bladwijzers.pin")}
        </label>
        <div className="dialog-actions">
          <Button onClick={onClose}>{t("bladwijzers.cancel")}</Button>
          <Button type="submit" variant="primary" busy={busy}>
            {t("bladwijzers.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export function FolderDialog({
  folder,
  parentId,
  folders,
  onClose,
  onSaved,
}: {
  folder: Folder | null;
  parentId: string | null;
  folders: readonly Folder[];
  onClose(): void;
  onSaved(): void;
}): JSX.Element {
  const [name, setName] = useState(folder?.name ?? "");
  const [color, setColor] = useState(folder?.color ?? "");
  const [parent, setParent] = useState((folder ? folder.parent_id : parentId) ?? "");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // An existing folder moves only between your own folders, and never into itself
  const inside = folder ? withBelow(folders, folder.id) : new Set<string>();
  const parents = folders.filter((f) => !inside.has(f.id) && (!folder || f.own));

  async function save(e: FormEvent): Promise<void> {
    e.preventDefault();
    setBusy(true);
    setError("");
    const body = { name: name.trim(), color, parent_id: parent || null };
    try {
      await api.request(folder ? "PATCH" : "POST", folder ? `${API}/mappen/${folder.id}` : `${API}/mappen`, body);
      onSaved();
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <Dialog title={t(folder ? "bladwijzers.editFolder" : "bladwijzers.newFolder")} size="s" onClose={onClose}>
      <form className="stack" onSubmit={(e) => void save(e)}>
        <Field label={t("bladwijzers.folderName")} error={error}>
          {(p) => (
            <input
              {...p}
              required
              maxLength={100}
              value={name}
              onChange={(e) => setName(e.target.value)}
              data-autofocus=""
            />
          )}
        </Field>
        <Field label={t("bladwijzers.folderParent")}>
          {(p) => (
            <select {...p} value={parent} onChange={(e) => setParent(e.target.value)}>
              <FolderOptions folders={parents} none={t("bladwijzers.folderTop")} />
            </select>
          )}
        </Field>
        <label className="check">
          <input type="checkbox" checked={!color} onChange={(e) => setColor(e.target.checked ? "" : "#1d5fd1")} />{" "}
          {t("bladwijzers.noColor")}
        </label>
        {color && (
          <Field label={t("bladwijzers.folderColor")}>
            {(p) => <input {...p} type="color" value={color} onChange={(e) => setColor(e.target.value)} />}
          </Field>
        )}
        <div className="dialog-actions">
          <Button onClick={onClose}>{t("bladwijzers.cancel")}</Button>
          <Button type="submit" variant="primary" busy={busy}>
            {t("bladwijzers.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

interface Person {
  id: string;
  display_name: string;
  email: string;
}
interface Sharing {
  members: { id: string; name: string; can_edit: boolean }[];
  public_url: string | null;
}

export function ShareDialog({
  folder,
  onClose,
  onChanged,
}: {
  folder: Folder;
  onClose(): void;
  onChanged(): void;
}): JSX.Element {
  const [sharing, setSharing] = useState<Sharing | null>(null);
  const [q, setQ] = useState("");
  const [found, setFound] = useState<Person[]>([]);
  const base = `${API}/mappen/${folder.id}`;

  const load = useCallback(() => {
    api.request<Sharing>("GET", `${base}/delen`).then(setSharing, fail);
  }, [base]);
  useEffect(load, [load]);

  useEffect(() => {
    const text = q.trim();
    if (!text) {
      setFound([]);
      return;
    }
    let stale = false;
    const timer = window.setTimeout(() => {
      api.directory(text).then(
        (d) => !stale && setFound(d.users),
        () => !stale && setFound([]),
      );
    }, 200);
    return () => {
      stale = true;
      window.clearTimeout(timer);
    };
  }, [q]);

  async function act(method: string, path: string, body?: unknown): Promise<void> {
    try {
      await api.request(method, `${base}${path}`, body);
    } catch (e) {
      fail(e);
    }
    load();
    onChanged();
  }

  const members = sharing?.members ?? [];
  const url = sharing?.public_url ? `${window.location.origin}${sharing.public_url}` : null;
  return (
    <Dialog
      title={t("bladwijzers.shareTitle", { name: folder.name })}
      onClose={onClose}
      actions={<Button onClick={onClose}>{t("bladwijzers.close")}</Button>}
    >
      <div className="stack">
        <p className="muted">{t("bladwijzers.shareIntro")}</p>
        {members.map((m) => (
          <div key={m.id} className="bm-bar">
            <strong>{m.name}</strong>
            <label className="check">
              <input
                type="checkbox"
                checked={m.can_edit}
                onChange={(e) => void act("PUT", `/leden/${m.id}`, { can_edit: e.target.checked })}
              />{" "}
              {t("bladwijzers.mayEdit")}
            </label>
            <IconButton
              icon="close"
              label={t("bladwijzers.removeMember", { name: m.name })}
              onClick={() => void act("DELETE", `/leden/${m.id}`)}
            />
          </div>
        ))}
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={t("bladwijzers.findPerson")}
          aria-label={t("bladwijzers.findPerson")}
          autoComplete="off"
        />
        {found
          .filter((p) => !members.some((m) => m.id === p.id))
          .map((p) => (
            <Button
              key={p.id}
              onClick={() => {
                setQ("");
                void act("PUT", `/leden/${p.id}`, { can_edit: false });
              }}
            >
              + {p.display_name} <span className="muted">{p.email}</span>
            </Button>
          ))}
        <h3>{t("bladwijzers.public")}</h3>
        <p className="muted">{t("bladwijzers.linkIntro")}</p>
        {url ? (
          <div className="bm-bar">
            <input readOnly value={url} aria-label={t("bladwijzers.public")} onFocus={(e) => e.target.select()} />
            <Button
              onClick={() =>
                void copyText(url).then((ok) =>
                  ok ? toast(t("bladwijzers.copied")) : toast(t("bladwijzers.copyFailed"), { kind: "error" }),
                )
              }
            >
              {t("bladwijzers.copyLink")}
            </Button>
            <Button onClick={() => void act("DELETE", "/link")}>{t("bladwijzers.removeLink")}</Button>
          </div>
        ) : (
          <p>
            <Button onClick={() => void act("POST", "/link")}>{t("bladwijzers.makeLink")}</Button>
          </p>
        )}
      </div>
    </Dialog>
  );
}

export function ToolsDialog({ onClose, onImported }: { onClose(): void; onImported(): void }): JSX.Element {
  const file = useRef<HTMLInputElement>(null);
  const mark = useRef<HTMLAnchorElement>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState("");

  // React does not allow a javascript: link in href, so set it on the element
  useEffect(() => {
    mark.current?.setAttribute("href", bookmarklet(window.location.origin));
  }, []);

  async function load(f: File): Promise<void> {
    if (f.size > MAX_IMPORT) {
      toast(t("bladwijzers.importTooBig"), { kind: "error" });
      return;
    }
    setBusy(true);
    setResult("");
    try {
      const r = await api.request<{ added: number; skipped: number; invalid: number }>("POST", `${API}/import`, {
        text: await f.text(),
      });
      setResult(t("bladwijzers.importDone", r));
      onImported();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      title={t("bladwijzers.tools")}
      onClose={onClose}
      actions={<Button onClick={onClose}>{t("bladwijzers.close")}</Button>}
    >
      <div className="stack">
        <h3>{t("bladwijzers.importTitle")}</h3>
        <p className="muted">{t("bladwijzers.importIntro")}</p>
        <p>
          <input
            ref={file}
            type="file"
            hidden
            accept=".html,.htm,.json,text/html,application/json"
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (f) void load(f);
            }}
          />
          <Button busy={busy} onClick={() => file.current?.click()}>
            {t("bladwijzers.importFile")}
          </Button>
        </p>
        {result && <p role="status">{result}</p>}
        <h3>{t("bladwijzers.exportTitle")}</h3>
        <p className="muted">{t("bladwijzers.exportIntro")}</p>
        <p>
          <Button onClick={() => void download(`${API}/export`, "bookmarks.html").catch(fail)}>
            {t("bladwijzers.export")}
          </Button>
        </p>
        <h3>{t("bladwijzers.buttonTitle")}</h3>
        <p className="muted">{t("bladwijzers.buttonIntro")}</p>
        <p>
          <a ref={mark} className="btn" onClick={(e) => e.preventDefault()}>
            {t("bladwijzers.button")}
          </a>
        </p>
      </div>
    </Dialog>
  );
}
