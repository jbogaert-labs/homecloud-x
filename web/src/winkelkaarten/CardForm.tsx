// Een kaart toevoegen of wijzigen: scannen, uit een foto of typen, met een voorbeeld van de code.

import { type FormEvent, type JSX, useRef, useState } from "react";
import { api } from "../api";
import { errorText, type MessageKey, t } from "../i18n";
import { uploadTo } from "../thuis/api";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";
import { CodeView } from "./CodeView";
import { CardCodeError, CODE_NAMES, CODES, type Code, guess, normal } from "./codes";
import type { Scan } from "./decode";
import { API, type Card, COLORS, colorOf } from "./model";
import { Scanner } from "./Scanner";
import "./winkelkaarten.css";

/** Waarom het nummer niet past, in de taal van de app. */
function reason(code: Code, number: string): string | null {
  if (!number.trim()) return null;
  try {
    normal(code, number);
    return null;
  } catch (e) {
    return e instanceof CardCodeError ? t(`winkelkaarten.bad.${e.code}` as MessageKey) : errorText(e);
  }
}

/** De foto in de map van de kaart (Bestanden → Thuis → Winkelkaarten) en aan de kaart gekoppeld. */
async function savePhoto(id: string, file: File): Promise<void> {
  const { folder_id } = await api.request<{ folder_id: string }>("POST", `${API}/${id}/map`);
  await uploadTo(folder_id, [file]);
  const { items } = await api.request<{ items: { id: string }[] }>("GET", `${API}/${id}/bestanden`);
  if (items[0]) await api.request("PATCH", `${API}/${id}`, { data: { foto: items[0].id } });
}

export function CardForm({ card, onClose, onSaved }: { card: Card | null; onClose(): void; onSaved(id: string): void }): JSX.Element {
  const [name, setName] = useState(card?.title ?? "");
  const [number, setNumber] = useState(card?.data.nummer ?? "");
  const [code, setCode] = useState<Code>(card?.data.codetype ?? "ean13");
  // Zodra iemand zelf kiest of scant, raadt typen het type niet meer
  const [chosen, setChosen] = useState(!!card);
  const [printed, setPrinted] = useState(card?.data.kaartnummer ?? "");
  const [color, setColor] = useState(card?.data.kleur ?? "");
  const [notes, setNotes] = useState(card?.data.notities ?? "");
  const [photo, setPhoto] = useState<File | null>(null);
  const [scanning, setScanning] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const picture = useRef<HTMLInputElement>(null);
  const bad = reason(code, number);

  function take(s: Scan): void {
    setScanning(false);
    setNumber(s.number);
    setCode(s.code);
    setChosen(true);
    setProblem(null);
    setMessage(t("winkelkaarten.form.found", { type: CODE_NAMES[s.code] }));
  }

  async function read(file: File | undefined): Promise<void> {
    if (!file) return;
    setScanning(false);
    setProblem(null);
    setMessage(t("winkelkaarten.form.reading"));
    try {
      const { readPhoto } = await import("./decode");
      const hit = await readPhoto(file);
      if (hit) return take(hit);
      setMessage(null);
      setProblem(t("winkelkaarten.form.notFound"));
    } catch {
      setMessage(null);
      setProblem(t("winkelkaarten.form.badPhoto"));
    }
  }

  async function save(e: FormEvent): Promise<void> {
    e.preventDefault();
    if (bad) return;
    setBusy(true);
    setProblem(null);
    const data = { nummer: number, codetype: code, kaartnummer: printed.trim() || null, kleur: color || null, notities: notes.trim() || null };
    try {
      const saved = await api.request<Card>(card ? "PATCH" : "POST", card ? `${API}/${card.id}` : API, { title: name, data });
      if (photo) await savePhoto(saved.id, photo).catch((err) => toast(t("winkelkaarten.form.photoFailed", { error: errorText(err) }), { kind: "error" }));
      onSaved(saved.id);
    } catch (err) {
      setProblem(errorText(err));
      setBusy(false);
    }
  }

  return (
    <Dialog title={card ? t("winkelkaarten.form.edit") : t("winkelkaarten.add")} onClose={onClose}>
      <form className="card-form" onSubmit={(e) => void save(e)}>
        <div className="card-row">
          <Button
            variant={card || scanning ? undefined : "primary"}
            icon="camera"
            onClick={() => {
              setProblem(null);
              setScanning(!scanning);
            }}
          >
            {scanning ? t("winkelkaarten.form.stop") : t("winkelkaarten.form.scan")}
          </Button>
          <Button icon="photo" onClick={() => picture.current?.click()}>
            {t("winkelkaarten.form.photo")}
          </Button>
          <input
            ref={picture}
            type="file"
            accept="image/*"
            hidden
            aria-label={t("winkelkaarten.form.photo")}
            onChange={(e) => {
              void read(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
        </div>
        {scanning && (
          <Scanner
            onScan={take}
            onError={(m) => {
              setScanning(false);
              setProblem(m);
            }}
          />
        )}
        <p role="status" className={message ? "card-found" : "card-none"}>
          {message}
        </p>
        {problem && (
          <p role="alert" className="field-error">
            {problem}
          </p>
        )}
        <Field label={t("winkelkaarten.form.name")}>{(c) => <input {...c} required maxLength={300} value={name} onChange={(e) => setName(e.target.value)} autoComplete="off" />}</Field>
        <Field label={t("winkelkaarten.form.number")} error={bad}>
          {(c) => (
            <input
              {...c}
              required
              value={number}
              onChange={(e) => {
                setNumber(e.target.value);
                setMessage(null);
                if (!chosen) setCode(guess(e.target.value));
              }}
              autoComplete="off"
              spellCheck={false}
            />
          )}
        </Field>
        <Field label={t("winkelkaarten.form.type")} hint={t("winkelkaarten.form.typeHint")}>
          {(c) => (
            <select
              {...c}
              value={code}
              onChange={(e) => {
                setCode(e.target.value as Code);
                setChosen(true);
              }}
            >
              {CODES.map((x) => (
                <option key={x} value={x}>
                  {CODE_NAMES[x]}
                </option>
              ))}
            </select>
          )}
        </Field>
        {number.trim() && !bad && (
          <figure className="card-preview">
            <CodeView code={code} number={number} name={name || t("winkelkaarten.form.name")} height={70} />
            <figcaption className="muted">{t("winkelkaarten.form.preview")}</figcaption>
          </figure>
        )}
        <fieldset className="card-colors">
          <legend>{t("winkelkaarten.form.color")}</legend>
          {[...COLORS].map((x, i) => (
            <label key={x} style={{ backgroundColor: x }}>
              <input type="radio" name="kleur" checked={(color || colorOf({ title: name, data: {} })) === x} onChange={() => setColor(x)} aria-label={t("winkelkaarten.form.colorN", { n: i + 1 })} />
            </label>
          ))}
        </fieldset>
        <Field label={t("winkelkaarten.form.printed")} hint={t("winkelkaarten.form.printedHint")}>
          {(c) => <input {...c} maxLength={200} value={printed} onChange={(e) => setPrinted(e.target.value)} autoComplete="off" />}
        </Field>
        <Field label={t("winkelkaarten.form.own")} hint={t("winkelkaarten.form.ownHint")}>
          {(c) => <input {...c} type="file" accept="image/*" onChange={(e) => setPhoto(e.target.files?.[0] ?? null)} />}
        </Field>
        <Field label={t("winkelkaarten.form.notes")}>{(c) => <textarea {...c} rows={2} maxLength={5000} value={notes} onChange={(e) => setNotes(e.target.value)} />}</Field>
        <div className="dialog-actions">
          <Button onClick={onClose}>{t("winkelkaarten.form.cancel")}</Button>
          <Button type="submit" variant="primary" busy={busy} disabled={!name.trim() || !number.trim() || !!bad}>
            {t("winkelkaarten.form.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
