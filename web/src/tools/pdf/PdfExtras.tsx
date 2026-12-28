// Parts of the PDF tools that are bigger than one row of options: a colour, the fields of a form
// (Fill in a form), texts placed on a page (Text on a page), and the table with the details per
// page (PDF info). The work itself is done by the server (app/routers/pdf_tools.py).

import { type JSX, useEffect, useId, useRef, useState } from "react";
import { api, errorFromBody } from "../../api";
import { errorText, type MessageKey, t } from "../../i18n";
import { Button, IconButton } from "../../ui/Button";
import { whenFree } from "../busy";
import { Check, NumberInput, Pick, Row, TextBox } from "../parts";
import { usePagePreview } from "./RedactBoxes";

export function ColorInput({ label, value, onChange }: { label: string; value: string; onChange(v: string): void }): JSX.Element {
  const id = useId();
  return (
    <span className="tools-pick">
      <label htmlFor={id}>{label}</label>
      <input id={id} type="color" value={/^#[0-9a-f]{6}$/i.test(value) ? value : "#000000"} onChange={(e) => onChange(e.target.value)} />
    </span>
  );
}

// --- Fill in a form ----------------------------------------------------------------------------

/** A field as /tools/pdf/form_fields gives it (app/pdftools/extra.form_fields). */
export interface FormField {
  name: string;
  type: "text" | "checkbox" | "radio" | "choice";
  value: string | boolean;
  label: string;
  read_only: boolean;
  required: boolean;
  options?: string[];
  multiline?: boolean;
  max_length?: number | null;
  can_clear?: boolean;
  editable?: boolean;
}

/** What Fill in a form sends: only the fields that were changed. */
export type FormValues = Record<string, string | boolean>;

/** A changed value; back at the value of the PDF the field drops out again. */
export function setValue(values: FormValues, field: FormField, value: string | boolean): FormValues {
  const next = { ...values };
  if (value === field.value) delete next[field.name];
  else next[field.name] = value;
  return next;
}

export function FormFill({
  source,
  password,
  values,
  onChange,
}: {
  source: { key: string; file?: File; id?: string } | null;
  password: string;
  values: FormValues;
  onChange(v: FormValues): void;
}): JSX.Element {
  const [fields, setFields] = useState<FormField[] | null>(null);
  const [skipped, setSkipped] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setFields(null);
    setError(null);
    if (!source) return;
    let live = true;
    const form = new FormData();
    if (source.file) form.append("files", source.file);
    if (source.id) form.append("ids", source.id);
    form.append("opts", JSON.stringify({ password: password || undefined }));
    (async () => {
      try {
        const res = await whenFree(() => api.rawRequest("/api/v1/tools/pdf/form_fields", { method: "POST", body: form }), { alive: () => live });
        if (!res.ok) throw errorFromBody(res.status, await res.json().catch(() => ({})));
        const body = (await res.json()) as { fields: FormField[]; skipped: number };
        if (!live) return;
        setFields(body.fields);
        setSkipped(body.skipped);
      } catch (e) {
        if (live) setError(errorText(e));
      }
    })();
    return () => {
      live = false;
    };
  }, [source?.key, password]);

  if (!source) return <p className="muted">{t("tools.pdf.formPick")}</p>;
  if (error) return <p role="alert">{error}</p>;
  if (!fields) return <p className="muted">{t("tools.pdf.formLoading")}</p>;
  const locked = fields.filter((f) => f.read_only).length;
  return (
    <div className="tools-pdf-form">
      {fields.length === 0 && <p className="muted">{t("tools.pdf.formNone")}</p>}
      {fields.map((f) => {
        const label = `${f.label || f.name}${f.required ? " *" : ""}`;
        const now = values[f.name] ?? f.value;
        const put = (v: string | boolean) => onChange(setValue(values, f, v));
        if (f.read_only)
          return (
            <p key={f.name} className="muted">
              {label}: {typeof f.value === "boolean" ? (f.value ? t("tools.pdf.yes") : t("tools.pdf.no")) : f.value || "–"} · {t("tools.pdf.formLocked")}
            </p>
          );
        if (f.type === "checkbox") return <Check key={f.name} label={label} checked={now === true} onChange={put} />;
        if (f.type === "radio" || (f.type === "choice" && !f.editable)) {
          const empty = f.type === "choice" || f.can_clear || now === "";
          const options: (readonly [string, string])[] = [...(empty ? [["", "–"] as const] : []), ...(f.options ?? []).map((x) => [x, x] as const)];
          return <Pick key={f.name} label={label} value={String(now)} options={options} onChange={put} />;
        }
        return <TextBox key={f.name} label={label} value={String(now)} onChange={(v) => put(f.max_length ? v.slice(0, f.max_length) : v)} rows={f.multiline ? 3 : 1} mono={false} />;
      })}
      {locked > 0 && <p className="muted">{t("tools.pdf.formLockedHint", { n: locked })}</p>}
      {skipped > 0 && <p className="muted">{t("tools.pdf.formSkipped", { n: skipped })}</p>}
    </div>
  );
}

// --- Text on a page ----------------------------------------------------------------------------

/** A text and where its top left corner goes: parts of the page (0 to 1) as you see it. */
export interface TextItem {
  page: number;
  x: number;
  y: number;
  text: string;
}

export const MAX_TEXTS = 200;
const clamp = (v: number) => Math.max(0, Math.min(0.99, v));

/** A new, still empty text at this spot. */
export function addText(items: TextItem[], page: number, x: number, y: number): TextItem[] {
  if (items.length >= MAX_TEXTS) return items;
  return [...items, { page, x: clamp(x), y: clamp(y), text: "" }];
}

export function TextItems({
  source,
  password,
  pages,
  value,
  onChange,
}: {
  source: { file?: File; id?: string } | null;
  password: string;
  pages: number | null;
  value: TextItem[];
  onChange(v: TextItem[]): void;
}): JSX.Element {
  const [page, setPage] = useState(1);
  const { src, failed } = usePagePreview(source, page, password);
  // Without a mouse: the spot in numbers (percent of the page)
  const [typed, setTyped] = useState({ x: 10, y: 10 });
  const list = useRef<HTMLUListElement>(null);
  const here = value.map((item, i) => ({ item, i })).filter(({ item }) => item.page === page);
  const pct = (v: number) => `${Math.round(v * 100)}%`;

  function add(x: number, y: number): void {
    const next = addText(value, page, x, y);
    if (next === value) return;
    onChange(next);
    // The new text is the last one of this page: write in it straight away
    window.setTimeout(() => list.current?.querySelector<HTMLTextAreaElement>("li:last-child textarea")?.focus(), 0);
  }

  return (
    <div className="tools-crop tools-redact">
      <Row>
        <NumberInput label={t("tools.pdf.redactPage")} value={page} min={1} max={pages ?? 9999} onChange={(v) => setPage(Math.max(1, v))} />
        <span className="muted">{t("tools.pdf.textCount", { n: value.filter((x) => x.text.trim()).length })}</span>
      </Row>
      {src ? (
        <div
          className="tools-crop-area tools-pdf-spots"
          role="group"
          aria-label={t("tools.pdf.textDraw")}
          onClick={(e) => {
            const r = e.currentTarget.getBoundingClientRect();
            if (r.width && r.height) add((e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height);
          }}
        >
          <img src={src} alt={t("tools.pdf.redactPreview", { n: page })} draggable={false} />
          {here.map(({ item, i }, n) => (
            <span key={i} className="tools-pdf-spot" style={{ left: pct(item.x), top: pct(item.y) }}>
              {n + 1}
            </span>
          ))}
        </div>
      ) : (
        <p className="muted">{failed ? t("tools.pdf.redactNoPreview") : source ? t("tools.crop.loading") : t("tools.pdf.textPickFirst")}</p>
      )}
      <fieldset className="tools-redact-typed">
        <legend>{t("tools.pdf.textTyped")}</legend>
        <Row>
          <NumberInput label={t("tools.crop.left")} value={typed.x} min={0} max={99} onChange={(x) => setTyped({ ...typed, x })} />
          <NumberInput label={t("tools.crop.top")} value={typed.y} min={0} max={99} onChange={(y) => setTyped({ ...typed, y })} />
          <Button disabled={!source} onClick={() => add(typed.x / 100, typed.y / 100)}>
            {t("tools.pdf.textAdd")}
          </Button>
        </Row>
      </fieldset>
      {here.length > 0 && (
        <ul className="tools-redact-list tools-pdf-texts" ref={list}>
          {here.map(({ item, i }, n) => (
            <li key={i}>
              <TextBox
                label={t("tools.pdf.textItem", { n: n + 1, x: pct(item.x), y: pct(item.y) })}
                value={item.text}
                onChange={(text) => onChange(value.map((x, j) => (j === i ? { ...x, text: text.slice(0, 2000) } : x)))}
                rows={Math.min(6, Math.max(1, item.text.split("\n").length))}
                mono={false}
              />
              <IconButton icon="close" label={t("tools.pdf.textRemove", { n: n + 1 })} onClick={() => onChange(value.filter((_, j) => j !== i))} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// --- PDF info: the details per page -----------------------------------------------------------

/** A row of `page_details` (app/pdftools/work.inspect): the size in mm and what is on the page. */
export interface PageDetail {
  page: number;
  width: number;
  height: number;
  rotation: number;
  characters: number;
  images: number;
  drawings: number;
  annotations: number;
}

/** The size as on the paper: millimetres, the same in every language. */
const size = (r: PageDetail): string => `${r.width} × ${r.height} mm`;

export function PageDetails({ rows, partial }: { rows: PageDetail[]; partial: boolean }): JSX.Element {
  const heads = ["page", "size", "rotation", "characters", "images", "drawings", "annotations"] as const;
  return (
    <details className="tools-pdf-pages">
      <summary>{t("tools.pdf.inspect.perPage")}</summary>
      <table className="tools-table">
        <thead>
          <tr>
            {heads.map((h) => (
              <th key={h} scope="col">
                {t(`tools.pdf.inspect.col.${h}` as MessageKey)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.page}>
              <th scope="row">{r.page}</th>
              <td>{size(r)}</td>
              <td>{r.rotation}°</td>
              <td>{r.characters}</td>
              <td>{r.images}</td>
              <td>{r.drawings}</td>
              <td>{r.annotations}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {partial && <p className="muted">{t("tools.pdf.inspect.perPagePartial", { n: rows.length })}</p>}
    </details>
  );
}
