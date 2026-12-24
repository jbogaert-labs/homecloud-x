// Het formulier van een gevolgde website: toevoegen en wijzigen, met een voorbeeld. De voorwaarden
// voor een melding en de browser staan ingeklapt: de meeste websites hebben ze niet nodig.

import { type FormEvent, type JSX, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button, IconButton } from "../ui/Button";
import { Field } from "../ui/Field";
import { API, type Watch } from "./WebsitesPage";
import {
  errorOf,
  type Facts,
  factsText,
  headersText,
  INTERVALS,
  intervalLabel,
  parseAmount,
  parseHeaders,
  type Step,
  type StepKind,
  STEPS,
} from "./util";

interface Props {
  watch: Watch | null;
  tags: string[];
  /** Een beheerder stelde de paginabrowser in */
  browser: boolean;
  onDone: (saved: Watch | null) => void;
}

interface Preview {
  title: string;
  text: string;
  facts: Facts | null;
  error: string | null;
}

const amountText = (n: number | null | undefined) => (n === null || n === undefined ? "" : String(n));

export function WatchForm({ watch, tags, browser, onDone }: Props): JSX.Element {
  const [v, setV] = useState({
    url: watch?.url ?? "",
    title: watch?.title ?? "",
    tag: watch?.tag ?? "",
    interval_min: watch?.interval_min ?? 60,
    kind: watch?.kind ?? ("text" as Watch["kind"]),
    filter: watch?.filter ?? "",
    ignore: watch?.ignore ?? "",
    notify: watch?.notify ?? true,
    words: watch?.words ?? "",
    gone: watch?.gone ?? "",
    stock: watch?.stock ?? false,
    browser: watch?.browser ?? false,
  });
  const [below, setBelow] = useState(amountText(watch?.below));
  const [above, setAbove] = useState(amountText(watch?.above));
  const [headers, setHeaders] = useState(headersText(watch?.headers ?? {}));
  const [steps, setSteps] = useState<Step[]>(watch?.steps ?? []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const product = v.kind === "product";
  const hasRules = Boolean(
    watch && (watch.words || watch.gone || watch.below !== null || watch.above !== null || watch.stock),
  );
  const hasMore = Boolean(watch && (watch.browser || headers));

  /** Wat we versturen, of null met een foutmelding. */
  function values() {
    const amounts = { below: parseAmount(below), above: parseAmount(above) };
    const own = parseHeaders(headers);
    if (amounts.below === undefined || amounts.above === undefined) setError(t("websites.amountWrong"));
    else if (own === null) setError(t("websites.headersWrong"));
    else return { ...v, ...amounts, stock: product && v.stock, headers: own, steps };
    return null;
  }

  async function run(work: (body: NonNullable<ReturnType<typeof values>>) => Promise<void>) {
    setError(null);
    const body = values();
    if (!body) return;
    setBusy(true);
    try {
      await work(body);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    void run(async (body) => {
      onDone(
        watch
          ? await api.request<Watch>("PATCH", `${API}/${watch.id}`, body)
          : await api.request<Watch>("POST", API, body),
      );
    });
  }

  function test() {
    void run(async (body) => {
      const { url, filter, ignore, kind } = body;
      const ask = { url, filter, ignore, kind, headers: body.headers, browser: body.browser, steps };
      setPreview(await api.request<Preview>("POST", `${API}/test`, ask));
    });
  }

  const setStep = (at: number, change: Partial<Step>) =>
    setSteps(steps.map((s, i) => (i === at ? { ...s, ...change } : s)));
  const intervals = INTERVALS.includes(v.interval_min)
    ? INTERVALS
    : [...INTERVALS, v.interval_min].sort((a, b) => a - b);

  return (
    <form className="stack websites-form" onSubmit={submit}>
      <h2>{watch ? t("websites.edit") : t("websites.add")}</h2>
      <Field label={t("websites.url")}>
        {(p) => (
          <input
            {...p}
            type="url"
            required
            value={v.url}
            onChange={(e) => setV({ ...v, url: e.target.value })}
            placeholder={t("websites.urlHint")}
          />
        )}
      </Field>
      <Field label={t("websites.name")} hint={t("websites.nameHint")}>
        {(p) => <input {...p} value={v.title} onChange={(e) => setV({ ...v, title: e.target.value })} />}
      </Field>
      <Field label={t("websites.tag")}>
        {(p) => (
          <>
            <input {...p} list="websites-tags" value={v.tag} onChange={(e) => setV({ ...v, tag: e.target.value })} />
            <datalist id="websites-tags">
              {tags.map((x) => (
                <option key={x} value={x} />
              ))}
            </datalist>
          </>
        )}
      </Field>
      <Field label={t("websites.interval")}>
        {(p) => (
          <select {...p} value={v.interval_min} onChange={(e) => setV({ ...v, interval_min: Number(e.target.value) })}>
            {intervals.map((m) => (
              <option key={m} value={m}>
                {intervalLabel(m)}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label={t("websites.kindLabel")} hint={product ? t("websites.productHint") : undefined}>
        {(p) => (
          <select {...p} value={v.kind} onChange={(e) => setV({ ...v, kind: e.target.value as Watch["kind"] })}>
            <option value="text">{t("websites.kinds.text")}</option>
            <option value="product">{t("websites.kinds.product")}</option>
          </select>
        )}
      </Field>
      <Field label={t("websites.filter")} hint={t("websites.filterHint")}>
        {(p) => (
          <input
            {...p}
            value={v.filter}
            onChange={(e) => setV({ ...v, filter: e.target.value })}
            placeholder={t("websites.filterExample")}
          />
        )}
      </Field>
      {!product && (
        <Field label={t("websites.ignore")} hint={t("websites.ignoreHint")}>
          {(p) => (
            <textarea {...p} rows={2} value={v.ignore} onChange={(e) => setV({ ...v, ignore: e.target.value })} />
          )}
        </Field>
      )}
      <label className="check">
        <input type="checkbox" checked={v.notify} onChange={(e) => setV({ ...v, notify: e.target.checked })} />{" "}
        {t("websites.notify")}
      </label>
      {v.notify && (
        <details open={hasRules}>
          <summary>{t("websites.when")}</summary>
          <div className="stack websites-extra">
            <p className="muted">{t("websites.whenHint")}</p>
            {product && (
              <label className="check">
                <input type="checkbox" checked={v.stock} onChange={(e) => setV({ ...v, stock: e.target.checked })} />{" "}
                {t("websites.backInStock")}
              </label>
            )}
            <div className="websites-pick">
              <Field label={t("websites.below")}>
                {(p) => (
                  <input
                    {...p}
                    inputMode="decimal"
                    size={10}
                    value={below}
                    onChange={(e) => setBelow(e.target.value)}
                  />
                )}
              </Field>
              <Field label={t("websites.above")}>
                {(p) => (
                  <input
                    {...p}
                    inputMode="decimal"
                    size={10}
                    value={above}
                    onChange={(e) => setAbove(e.target.value)}
                  />
                )}
              </Field>
            </div>
            <p className="muted">{t("websites.amountHint")}</p>
            {!product && (
              <>
                <Field label={t("websites.words")} hint={t("websites.oneLine")}>
                  {(p) => (
                    <textarea {...p} rows={2} value={v.words} onChange={(e) => setV({ ...v, words: e.target.value })} />
                  )}
                </Field>
                <Field label={t("websites.gone")} hint={t("websites.oneLine")}>
                  {(p) => (
                    <textarea {...p} rows={2} value={v.gone} onChange={(e) => setV({ ...v, gone: e.target.value })} />
                  )}
                </Field>
              </>
            )}
          </div>
        </details>
      )}
      <details open={hasMore}>
        <summary>{t("websites.more")}</summary>
        <div className="stack websites-extra">
          <Field label={t("websites.headers")} hint={t("websites.headersHint")}>
            {(p) => (
              <textarea
                {...p}
                rows={2}
                spellCheck={false}
                value={headers}
                onChange={(e) => setHeaders(e.target.value)}
              />
            )}
          </Field>
          <div>
            <label className="check">
              <input
                type="checkbox"
                checked={v.browser}
                disabled={!browser && !v.browser}
                onChange={(e) => setV({ ...v, browser: e.target.checked })}
              />{" "}
              {t("websites.browser")}
            </label>
            <p className="muted">{t(browser ? "websites.browserHint" : "websites.browserOff")}</p>
          </div>
          {v.browser && (
            <fieldset className="websites-steps">
              <legend>{t("websites.steps")}</legend>
              <p className="muted">{t("websites.stepsHint")}</p>
              {steps.map((s, i) => (
                // De stappen hebben geen eigen id; de volgorde is wat ze zijn
                <div key={i} className="websites-step">
                  <Field label={t("websites.step", { n: i + 1 })}>
                    {(p) => (
                      <select
                        {...p}
                        value={s.do}
                        onChange={(e) => setStep(i, { do: e.target.value as StepKind, selector: "", text: "" })}
                      >
                        {STEPS.map((k) => (
                          <option key={k} value={k}>
                            {t(`websites.stepKinds.${k}`)}
                          </option>
                        ))}
                      </select>
                    )}
                  </Field>
                  {(s.do === "click" || s.do === "type") && (
                    <Field label={t("websites.selector")}>
                      {(p) => (
                        <input
                          {...p}
                          required
                          value={s.selector}
                          onChange={(e) => setStep(i, { selector: e.target.value })}
                        />
                      )}
                    </Field>
                  )}
                  {s.do === "type" && (
                    <Field label={t("websites.stepText")}>
                      {(p) => <input {...p} value={s.text} onChange={(e) => setStep(i, { text: e.target.value })} />}
                    </Field>
                  )}
                  {s.do === "wait" && (
                    <Field label={t("websites.seconds")}>
                      {(p) => (
                        <input
                          {...p}
                          type="number"
                          min={0}
                          max={30}
                          required
                          value={s.text}
                          onChange={(e) => setStep(i, { text: e.target.value })}
                        />
                      )}
                    </Field>
                  )}
                  <IconButton
                    icon="trash"
                    label={t("websites.stepRemove", { n: i + 1 })}
                    onClick={() => setSteps(steps.filter((_, j) => j !== i))}
                  />
                </div>
              ))}
              {steps.length < 20 && (
                <Button onClick={() => setSteps([...steps, { do: "click", selector: "", text: "" }])}>
                  {t("websites.stepAdd")}
                </Button>
              )}
            </fieldset>
          )}
        </div>
      </details>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <p>
        <Button type="submit" disabled={busy}>
          {t("websites.save")}
        </Button>{" "}
        <Button disabled={busy || !v.url} onClick={test}>
          {t("websites.preview")}
        </Button>{" "}
        <Button onClick={() => onDone(null)}>{t("websites.cancel")}</Button>
      </p>
      {preview && (
        <div aria-live="polite">
          {preview.error && <p className="field-error">{errorOf(preview.error)}</p>}
          {preview.title && <p className="muted">{preview.title}</p>}
          {preview.facts ? (
            <p className="websites-facts">{factsText(preview.facts)}</p>
          ) : (
            !preview.error && <pre className="websites-text">{preview.text || t("websites.previewEmpty")}</pre>
          )}
        </div>
      )}
    </form>
  );
}
