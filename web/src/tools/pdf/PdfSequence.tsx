// Saved sequences of PDF operations, like the pipelines of Stirling-PDF: every PDF tool can add its
// settings as a step, and this page runs the steps after each other on one or more PDFs, or on all
// PDFs in a folder. The server does one PDF per request (app/routers/pdf_tools.py, op "sequence"),
// so a long list shows its progress and can be stopped.

import { type JSX, useEffect, useRef, useState } from "react";
import { api, type FileNode } from "../../api";
import { browserApi } from "../../browser/api";
import { FolderPicker } from "../../FolderPicker";
import { errorText, type MessageKey, t } from "../../i18n";
import { Link, nodeHref } from "../../links";
import { useLocation } from "../../router";
import { Button, IconButton } from "../../ui/Button";
import { Dialog } from "../../ui/Dialog";
import { confirm, prompt } from "../../ui/dialogs";
import { Field } from "../../ui/Field";
import { Spinner } from "../../ui/Spinner";
import { toast } from "../../ui/toast";
import { whenFree } from "../busy";
import { downloadBlob, FileButton, FilePicker, Row } from "../parts";
import { errorOf, fileName, PdfNav } from "./PdfTool";

const API = "/api/v1/tools/pdf-sequences";
export const MAX_STEPS = 10;
/** These give no PDF, so nothing can follow them (FINAL in pdf_tools.py). */
const FINAL: ReadonlySet<string> = new Set(["to_images", "text", "extract_images", "attachments", "export", "javascript"]);

export interface Step {
  tool: string;
  op: string;
  opts: Record<string, unknown>;
}
export interface Sequence {
  name: string;
  steps: Step[];
}
interface Source {
  key: string;
  name: string;
  id?: string;
  file?: File;
}

/** Why this step cannot go behind the others, or null. */
export function blocked(s: Sequence): "full" | "final" | null {
  if (s.steps.length >= MAX_STEPS) return "full";
  return s.steps.some((x) => FINAL.has(x.op)) ? "final" : null;
}

/** Can the server run this? A step that gives no PDF has to be the last one. */
export const runnable = (s: Sequence): boolean => s.steps.length > 0 && s.steps.slice(0, -1).every((x) => !FINAL.has(x.op));

/** The PDFs of a folder, without what an earlier run put there ("scan (bewerkt).pdf"). */
export const pdfsOf = (nodes: readonly FileNode[]): FileNode[] =>
  nodes.filter((n) => n.kind === "file" && /\.pdf$/i.test(n.name) && !/ \(bewerkt(, [^)]*)?\)( \(\d+\))?\.pdf$/i.test(n.name));

/** Sequences from an exported file: one sequence, a list of them or {items}; null when the
 * file is something else. The server still checks the steps themselves when they are stored. */
export function parseSequences(text: string): Sequence[] | null {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    return null;
  }
  const inner = data && typeof data === "object" ? (data as { items?: unknown }).items : undefined;
  const list: unknown[] = Array.isArray(data) ? data : Array.isArray(inner) ? inner : [data];
  const out: Sequence[] = [];
  for (const item of list) {
    const { name, steps } = (item && typeof item === "object" ? item : {}) as { name?: unknown; steps?: unknown };
    if (typeof name !== "string" || !name.trim() || !Array.isArray(steps) || !steps.length || steps.length > MAX_STEPS) return null;
    const clean: Step[] = [];
    for (const step of steps) {
      const { tool, op, opts } = (step && typeof step === "object" ? step : {}) as { tool?: unknown; op?: unknown; opts?: unknown };
      if (typeof tool !== "string" || !/^[a-z_]{1,40}$/.test(tool) || typeof op !== "string" || !opts || typeof opts !== "object" || Array.isArray(opts)) return null;
      clean.push({ tool, op, opts: opts as Record<string, unknown> });
    }
    out.push({ name: name.trim().slice(0, 100), steps: clean });
  }
  return out.length ? out : null;
}

/** A name that is not taken yet: "Scan", "Scan (2)", ... */
export function freeName(name: string, taken: readonly string[]): string {
  let next = name;
  for (let k = 2; taken.includes(next); k++) next = `${name.slice(0, 94)} (${k})`;
  return next;
}

const load = () => api.request<{ items: Sequence[] }>("GET", API).then((r) => r.items);
const store = (items: Sequence[]) => api.request<{ items: Sequence[] }>("PUT", API, { items }).then((r) => r.items);
const stepName = (s: Step): string => t(`tools.items.pdf-${s.tool}.name` as MessageKey);

/** The button of a PDF tool: its settings become a step of a new or saved sequence. */
export function AddStep({ step, disabled }: { step(): Step; disabled: boolean }): JSX.Element {
  const [items, setItems] = useState<Sequence[] | null>(null);
  const [which, setWhich] = useState(-1);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function open(): Promise<void> {
    setBusy(true);
    try {
      const got = await load();
      setItems(got);
      setWhich(got.length - 1);
      setName("");
      setError(null);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  const why = items && which >= 0 ? blocked(items[which]) : null;
  async function add(): Promise<void> {
    if (!items) return;
    setBusy(true);
    setError(null);
    const target = which >= 0 ? items[which].name : name.trim();
    const next = which >= 0 ? items.map((x, i) => (i === which ? { ...x, steps: [...x.steps, step()] } : x)) : [...items, { name: target, steps: [step()] }];
    try {
      await store(next);
      setItems(null);
      toast(t("tools.sequence.added", { name: target }));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Button variant="ghost" icon="list" busy={busy && !items} disabled={disabled || busy} onClick={() => void open()}>
        {t("tools.sequence.add")}
      </Button>
      {items && (
        <Dialog
          title={t("tools.sequence.addTitle")}
          onClose={() => setItems(null)}
          actions={
            <>
              <Button onClick={() => setItems(null)}>{t("common.cancel")}</Button>
              <Button variant="primary" busy={busy} disabled={which >= 0 ? why !== null : !name.trim()} onClick={() => void add()}>
                {t("tools.sequence.addDo")}
              </Button>
            </>
          }
        >
          <p className="muted">{t("tools.sequence.addText")}</p>
          {items.length > 0 && (
            <Field label={t("tools.sequence.which")}>
              {(c) => (
                <select {...c} value={which} onChange={(e) => setWhich(Number(e.target.value))}>
                  {items.map((x, i) => (
                    <option key={i} value={i}>
                      {x.name}
                    </option>
                  ))}
                  <option value={-1}>{t("tools.sequence.newOne")}</option>
                </select>
              )}
            </Field>
          )}
          {which < 0 && (
            <Field label={t("tools.sequence.name")} hint={t("tools.sequence.nameHint")}>
              {(c) => <input {...c} value={name} maxLength={100} onChange={(e) => setName(e.target.value)} />}
            </Field>
          )}
          {why && <p role="alert">{t(`tools.sequence.${why}`, { n: MAX_STEPS })}</p>}
          {error && <p role="alert">{error}</p>}
        </Dialog>
      )}
    </>
  );
}

export function PdfSequence(): JSX.Element {
  const { query } = useLocation();
  const ids = query.get("ids") ?? "";
  const [items, setItems] = useState<Sequence[] | null>(null);
  const [which, setWhich] = useState(0);
  const [sources, setSources] = useState<Source[]>([]);
  const [picking, setPicking] = useState(false);
  const [password, setPassword] = useState("");
  const [at, setAt] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<{ count: number; saved: FileNode[]; failed: { name: string; why: string }[] } | null>(null);
  const stop = useRef(false);

  useEffect(() => {
    load().then(setItems, (e) => setError(errorText(e)));
    return () => {
      stop.current = true; // leaving the page ends the run after this PDF
    };
  }, []);

  useEffect(() => {
    let live = true;
    const list = ids.split(",").filter(Boolean).slice(0, 100);
    if (list.length)
      void Promise.all(list.map((id) => api.request<FileNode>("GET", `/api/v1/files/${encodeURIComponent(id)}`).catch(() => null))).then((nodes) => {
        if (live) use(nodes.filter((n): n is FileNode => n !== null && n.kind === "file" && /\.pdf$/i.test(n.name)));
      });
    return () => {
      live = false;
    };
  }, [ids]);

  function use(nodes: FileNode[]): void {
    setSources(nodes.map((n) => ({ key: n.id, id: n.id, name: n.name })));
    setDone(null);
  }

  async function save(next: Sequence[]): Promise<boolean> {
    setError(null);
    try {
      setItems(await store(next));
      return true;
    } catch (e) {
      setError(errorText(e));
      return false;
    }
  }

  /** The sequence as a file, to keep or to give to someone else. */
  function exportOne(sequence: Sequence): void {
    const text = JSON.stringify({ name: sequence.name, steps: sequence.steps }, null, 2);
    downloadBlob(new Blob([text], { type: "application/json" }), `${sequence.name.replace(/[\\/:*?"<>|]/g, "-")}.json`);
  }

  async function importFile(file: File): Promise<void> {
    if (!items) return;
    const found = file.size <= 1024 * 1024 ? parseSequences(await file.text()) : null;
    if (!found) return setError(t("tools.sequence.importBad"));
    const next = [...items];
    for (const s of found) next.push({ ...s, name: freeName(s.name, next.map((x) => x.name)) });
    if (await save(next)) {
      setWhich(next.length - 1);
      toast(t("tools.sequence.imported", { n: found.length }));
    }
  }

  async function fromFolder(id: string, name: string): Promise<void> {
    setPicking(false);
    setError(null);
    try {
      const found: FileNode[] = [];
      let after: string | undefined;
      do {
        const page = await browserApi.page(id, { kind: "file", limit: 500, after });
        found.push(...page.children);
        after = page.next ?? undefined;
      } while (after);
      const pdfs = pdfsOf(found);
      use(pdfs);
      if (!pdfs.length) setError(t("tools.sequence.folderNone", { name }));
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function run(sequence: Sequence): Promise<void> {
    stop.current = false;
    setError(null);
    setDone(null);
    const result = { count: 0, saved: [] as FileNode[], failed: [] as { name: string; why: string }[] };
    const opts = JSON.stringify({ steps: sequence.steps.map(({ op, opts: o }) => ({ op, opts: o })), ...(password ? { password } : {}) });
    for (const [i, s] of sources.entries()) {
      if (stop.current) break;
      setAt(i);
      const form = new FormData();
      if (s.file) form.append("files", s.file);
      if (s.id) form.append("ids", s.id);
      form.append("opts", opts);
      form.append("save", s.id ? "true" : "false");
      try {
        const res = await whenFree(() => api.rawRequest("/api/v1/tools/pdf/sequence", { method: "POST", body: form }));
        if (!res.ok) throw new Error(await errorOf(res));
        if (s.id) result.saved.push(...((await res.json()) as { nodes: FileNode[] }).nodes);
        else downloadBlob(await res.blob(), fileName(res, "resultaat.pdf"));
        result.count++;
      } catch (e) {
        result.failed.push({ name: s.name, why: errorText(e) });
      }
    }
    setAt(null);
    setDone(result);
  }

  const current = items?.[which];
  const change = (steps: Step[]) => items && void save(items.map((x, i) => (i === which ? { ...x, steps } : x)));

  function move(i: number, by: number): void {
    if (!current) return;
    const steps = [...current.steps];
    const [x] = steps.splice(i, 1);
    steps.splice(i + by, 0, x);
    if (runnable({ name: "", steps })) change(steps);
    else setError(t("tools.sequence.order"));
  }

  async function rename(): Promise<void> {
    if (!items || !current) return;
    const name = await prompt({ title: t("tools.sequence.rename"), label: t("tools.sequence.name"), initial: current.name, confirm: t("tools.shortcuts.save") });
    if (name?.trim()) await save(items.map((x, i) => (i === which ? { ...x, name: name.trim().slice(0, 100) } : x)));
  }

  async function remove(): Promise<void> {
    if (!items || !current) return;
    if (!(await confirm({ title: t("tools.sequence.delete"), message: t("tools.sequence.deleteText", { name: current.name }), confirm: t("tools.sequence.delete"), danger: true }))) return;
    await save(items.filter((_, i) => i !== which));
    setWhich(0);
  }

  if (!items) return error ? <p role="alert">{error}</p> : <Spinner />;
  const running = at !== null;
  return (
    <>
      <PdfNav current="sequence" ids={ids} />
      {!current ? (
        <>
          <p>{t("tools.sequence.none")}</p>
          <FileButton label={t("tools.sequence.import")} accept=".json,application/json" onFile={(f) => void importFile(f)} />
        </>
      ) : (
        <>
          <Row>
            <Field label={t("tools.sequence.which")}>
              {(c) => (
                <select {...c} value={which} disabled={running} onChange={(e) => setWhich(Number(e.target.value))}>
                  {items.map((x, i) => (
                    <option key={i} value={i}>
                      {x.name}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <IconButton icon="rename" label={t("tools.sequence.rename")} disabled={running} onClick={() => void rename()} />
            <IconButton icon="trash" label={t("tools.sequence.delete")} disabled={running} onClick={() => void remove()} />
            <IconButton icon="download" label={t("tools.sequence.export")} onClick={() => exportOne(current)} />
            {!running && <FileButton label={t("tools.sequence.import")} accept=".json,application/json" onFile={(f) => void importFile(f)} />}
          </Row>
          <h3>{t("tools.sequence.steps")}</h3>
          <ol className="tools-pdf-list tools-pdf-steps">
            {current.steps.map((s, i) => (
              <li key={i}>
                <span className="tools-pdf-name">
                  {i + 1}. {stepName(s)}
                </span>
                <IconButton icon="chevron-up" label={t("tools.shortcuts.up")} disabled={running || i === 0} onClick={() => move(i, -1)} />
                <IconButton icon="chevron-down" label={t("tools.shortcuts.down")} disabled={running || i === current.steps.length - 1} onClick={() => move(i, 1)} />
                <IconButton
                  icon="close"
                  label={t("tools.sequence.removeStep", { n: i + 1 })}
                  disabled={running || current.steps.length === 1}
                  onClick={() => change(current.steps.filter((_, k) => k !== i))}
                />
              </li>
            ))}
          </ol>
          <h3>{t("tools.sequence.on")}</h3>
          <Row>
            <FilePicker
              label={t("tools.pdf.chooseFile")}
              accept=".pdf,application/pdf"
              multiple
              onFiles={(files) => {
                setSources(files.map((f, i) => ({ key: `${i}-${f.name}`, name: f.name, file: f })));
                setDone(null);
              }}
            />
            <Button icon="folder" disabled={running} onClick={() => setPicking(true)}>
              {t("tools.sequence.folder")}
            </Button>
          </Row>
          {sources.length > 0 && (
            <details open={sources.length <= 10}>
              <summary>{t("tools.sequence.found", { n: sources.length })}</summary>
              <ul className="tools-pdf-list">
                {sources.map((s) => (
                  <li key={s.key}>
                    <span className="tools-pdf-name">{s.name}</span>
                    <IconButton icon="close" label={t("tools.shortcuts.remove")} disabled={running} onClick={() => setSources(sources.filter((x) => x.key !== s.key))} />
                  </li>
                ))}
              </ul>
              <p className="muted">{sources[0].id ? t("tools.sequence.where") : t("tools.sequence.whereUpload")}</p>
            </details>
          )}
          <Field label={t("tools.sequence.password")}>
            {(c) => <input {...c} type="password" autoComplete="off" value={password} disabled={running} onChange={(e) => setPassword(e.target.value)} />}
          </Field>
          <Row>
            <Button variant="primary" busy={running} disabled={running || !sources.length || !runnable(current)} onClick={() => void run(current)}>
              {t("tools.sequence.run")}
            </Button>
            {running && <Button onClick={() => (stop.current = true)}>{t("tools.sequence.stop")}</Button>}
          </Row>
          {at !== null && <p role="status">{t("tools.sequence.progress", { n: at + 1, total: sources.length, name: sources[at]?.name ?? "" })}</p>}
        </>
      )}
      {error && <p role="alert">{error}</p>}
      {done && (
        <section aria-live="polite">
          <p>{t("tools.sequence.done", { n: done.count })}</p>
          {done.saved.length > 0 && (
            <ul className="tools-pdf-saved">
              {done.saved.map((n) => (
                <li key={n.id}>
                  <Link to={nodeHref(n)}>{n.name}</Link>
                </li>
              ))}
            </ul>
          )}
          {done.failed.length > 0 && (
            <>
              <p>{t("tools.sequence.failed")}</p>
              <ul>
                {done.failed.map((f, i) => (
                  <li key={i}>
                    {f.name}: {f.why}
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      )}
      {picking && (
        <FolderPicker
          title={t("tools.sequence.folderTitle")}
          action={t("tools.sequence.folderDo")}
          startId={null}
          onPick={(id, folder) => void fromFolder(id, folder.name)}
          onClose={() => setPicking(false)}
        />
      )}
    </>
  );
}
