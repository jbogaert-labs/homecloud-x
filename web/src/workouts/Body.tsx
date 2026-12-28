// Lichaam: gewicht (met BMI en energieverbruik), lichaamsmaten per soort (taille, borst, vetpercentage,
// ...) en voortgangsfoto's (in Bestanden, Sport/Voortgangsfoto's) met naast elkaar vergelijken.
//
// The kinds of measurements stand under a group, in an order the user picks, each with a line
// or bars; a day can hold several values, each with its time. The waist-to-height ratio stands
// next to the BMI.

import { type FormEvent, type JSX, useCallback, useEffect, useId, useRef, useState } from "react";
import { api } from "../api";
import { fmt, t } from "../i18n";
import { Button, IconButton } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { confirm } from "../ui/dialogs";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { Tabs } from "../ui/Tabs";
import { fail, get, send, W, type Weight } from "./api";
import { LineChart } from "./charts";
import { bmi, bmr, type MeasureCat, type Photo, todayIso, useProfile, waistCm, waistToHeight } from "./meer";
import { moment } from "./trend";
import { dayText, WeightView } from "./Weight";

const PARTS = ["gewicht", "maten", "fotos"] as const;
type Part = (typeof PARTS)[number];

export function BodyView({ part }: { part: string | undefined }): JSX.Element {
  const cur: Part = (PARTS as readonly string[]).includes(part ?? "") ? (part as Part) : "gewicht";
  return (
    <div className="wo-stack">
      <Tabs
        label={t("workouts.tabs.body")}
        current={cur}
        tabs={PARTS.map((p) => ({ id: p, label: t(`workouts.body.${p}`), href: `/sport/workouts/lichaam/${p}` }))}
      />
      {cur === "gewicht" && (
        <>
          <EnergyCard />
          <WeightView />
        </>
      )}
      {cur === "maten" && <MeasuresView />}
      {cur === "fotos" && <PhotosView />}
    </div>
  );
}

function EnergyCard(): JSX.Element | null {
  const profile = useProfile();
  const [last, setLast] = useState<number | null>(null);
  const [waist, setWaist] = useState<number | null>(null);
  useEffect(() => {
    get<Weight[]>("/weight").then((r) => setLast(r[r.length - 1]?.weight ?? null), () => setLast(null));
    get<MeasureCat[]>("/measures").then((r) => setWaist(waistCm(r)), () => setWaist(null));
  }, []);
  if (!profile.height_cm) return <p className="muted">{t("workouts.body.needProfile")}</p>;
  const ratio = waist ? waistToHeight(waist, profile.height_cm) : null;
  if (!last && !ratio) return <p className="muted">{t("workouts.body.needProfile")}</p>;
  const b = last ? bmi(last, profile.height_cm) : null;
  const age = profile.birth_year ? new Date().getFullYear() - profile.birth_year : null;
  const base = last && age ? bmr(last, profile.height_cm, age, profile.sex) : null;
  const band = b === null ? "normal" : b < 18.5 ? "under" : b < 25 ? "normal" : b < 30 ? "over" : "obese";
  return (
    <>
      <dl className="wo-stats">
        {b !== null && (
          <div>
            <dt>{t("workouts.body.bmi")}</dt>
            <dd>
              {fmt.number(b)} <span className="muted">{t(`workouts.body.band.${band}`)}</span>
            </dd>
          </div>
        )}
        {ratio && (
          <div>
            <dt>{t("workouts.body.whtr")}</dt>
            <dd>
              {fmt.number(ratio.ratio)} <span className="muted">{t(`workouts.body.whtrBand.${ratio.band}`)}</span>
            </dd>
          </div>
        )}
        {base && (
          <>
            <div>
              <dt>{t("workouts.body.bmr")}</dt>
              <dd>{t("workouts.body.kcal", { n: fmt.number(base) })}</dd>
            </div>
            <div>
              <dt>{t("workouts.body.tdee")}</dt>
              <dd>{t("workouts.body.kcal", { n: fmt.number(Math.round(base * profile.activity)) })}</dd>
            </div>
          </>
        )}
      </dl>
      {!ratio && <p className="muted">{t("workouts.body.needWaist")}</p>}
    </>
  );
}

/** The kinds in the order of the server, gathered under their group: a group stands where its
 * first kind stands. */
function grouped(cats: readonly MeasureCat[]): { group: string; cats: MeasureCat[] }[] {
  const out: { group: string; cats: MeasureCat[] }[] = [];
  for (const c of cats) {
    let g = out.find((x) => x.group === c.group);
    if (!g) {
      g = { group: c.group, cats: [] };
      out.push(g);
    }
    g.cats.push(c);
  }
  return out;
}

function catName(c: Pick<MeasureCat, "name" | "unit">): string {
  return c.unit ? `${c.name} (${c.unit})` : c.name;
}

function MeasuresView(): JSX.Element {
  const [cats, setCats] = useState<MeasureCat[] | null>(null);
  const [cat, setCat] = useState("");
  const [day, setDay] = useState(todayIso());
  const [time, setTime] = useState("");
  const timeHint = useId();
  const [value, setValue] = useState("");
  const [editing, setEditing] = useState<MeasureCat | "new" | null>(null);
  const load = useCallback(() => {
    get<MeasureCat[]>("/measures").then((r) => {
      setCats(r);
      setCat((c) => (c && r.some((x) => x.id === c) ? c : (r[0]?.id ?? "")));
    }, fail);
  }, []);
  useEffect(load, [load]);

  async function add(e: FormEvent): Promise<void> {
    e.preventDefault();
    const v = Number(value.replace(",", "."));
    if (!cat || !value.trim() || !Number.isFinite(v)) return;
    try {
      await send("PUT", `/measures/${cat}/values`, { day, time, value: v, note: "" });
      setValue("");
      load();
    } catch (err) {
      fail(err);
    }
  }

  async function removeCat(c: MeasureCat): Promise<void> {
    if (!(await confirm({ title: t("workouts.measures.deleteTitle", { name: c.name }), confirm: t("workouts.delete"), danger: true }))) return;
    send("DELETE", `/measures/${c.id}`).then(load, fail);
  }

  if (!cats) return <Spinner />;
  const groups = grouped(cats);

  /** One place up or down within its group; the whole order goes to the server. */
  function move(c: MeasureCat, delta: -1 | 1): void {
    const next = groups.flatMap((g) => {
      const at = g.cats.indexOf(c);
      const other = g.cats[at + delta];
      if (at < 0 || !other) return g.cats;
      const list = [...g.cats];
      list[at] = other;
      list[at + delta] = c;
      return list;
    });
    setCats(next);
    send("PUT", "/measures/order", { ids: next.map((x) => x.id) }).then(load, fail);
  }

  const current = cats.find((c) => c.id === cat);
  return (
    <div className="wo-stack">
      {cats.length === 0 ? (
        <p className="muted">{t("workouts.measures.empty")}</p>
      ) : (
        <form className="wo-card wo-grid wo-entry" onSubmit={(e) => void add(e)}>
          <Field label={t("workouts.measures.kind")}>
            {(c) => (
              <select {...c} value={cat} onChange={(e) => setCat(e.target.value)}>
                {groups.map((g) =>
                  g.group ? (
                    <optgroup key={g.group} label={g.group}>
                      {g.cats.map((x) => (
                        <option key={x.id} value={x.id}>
                          {catName(x)}
                        </option>
                      ))}
                    </optgroup>
                  ) : (
                    g.cats.map((x) => (
                      <option key={x.id} value={x.id}>
                        {catName(x)}
                      </option>
                    ))
                  ),
                )}
              </select>
            )}
          </Field>
          <Field label={t("workouts.weight.day")}>{(c) => <input {...c} type="date" required value={day} onChange={(e) => setDay(e.target.value)} />}</Field>
          <Field label={t("workouts.weight.time")}>
            {(c) => <input {...c} aria-describedby={timeHint} type="time" value={time} onChange={(e) => setTime(e.target.value.slice(0, 5))} />}
          </Field>
          <Field label={t("workouts.measures.value")}>{(c) => <input {...c} inputMode="decimal" required value={value} onChange={(e) => setValue(e.target.value)} />}</Field>
          <div className="wo-actions wo-actions-start">
            <Button type="submit" variant="primary">
              {t("workouts.weight.add")}
            </Button>
          </div>
          <p id={timeHint} className="muted wo-entry-hint">
            {t("workouts.weight.timeHint")}
          </p>
        </form>
      )}
      <div className="wo-actions wo-actions-start">
        <Button onClick={() => setEditing("new")}>{t("workouts.measures.new")}</Button>
      </div>
      {current && current.values.length > 0 && (
        <LineChart
          title={current.name}
          bars={current.chart === "bar"}
          zero={`0 ${current.unit}`.trim()}
          points={current.values.map((v) => ({
            x: moment(v.day, v.time),
            y: v.value,
            label: dayText(v.day, v.time),
            text: `${fmt.number(v.value)} ${current.unit}`.trim(),
          }))}
        />
      )}
      {groups.map((g) => (
        <div key={g.group} className="wo-stack">
          {g.group && <h2 className="wo-title">{g.group}</h2>}
          {g.cats.map((c, n) => (
            <section key={c.id} className="wo-card">
              <div className="wo-day-head">
                <h2>{catName(c)}</h2>
                <IconButton icon="chevron-up" label={t("workouts.measures.up", { name: c.name })} disabled={n === 0} onClick={() => move(c, -1)} />
                <IconButton icon="chevron-down" label={t("workouts.measures.down", { name: c.name })} disabled={n === g.cats.length - 1} onClick={() => move(c, 1)} />
                <Button variant="link" onClick={() => setEditing(c)}>
                  {t("workouts.edit")}
                </Button>
                <Button variant="link" onClick={() => void removeCat(c)}>
                  {t("workouts.delete")}
                </Button>
              </div>
              {c.values.length === 0 ? (
                <p className="muted">–</p>
              ) : (
                <ul className="wo-list">
                  {[...c.values].reverse().map((v) => (
                    <li key={v.id} className="wo-row wo-row-inline">
                      <span className="wo-row-title">
                        {fmt.number(v.value)} {c.unit}
                      </span>
                      <span className="muted">{dayText(v.day, v.time)}</span>
                      <IconButton
                        icon="trash"
                        label={t("workouts.measures.removeValue", { name: c.name, day: dayText(v.day, v.time) })}
                        onClick={() => {
                          send("DELETE", `/measures/${c.id}/values/entry/${v.id}`).then(load, fail);
                        }}
                      />
                    </li>
                  ))}
                </ul>
              )}
            </section>
          ))}
        </div>
      ))}
      {editing && (
        <MeasureDialog
          cat={editing === "new" ? null : editing}
          groups={groups.map((g) => g.group).filter(Boolean)}
          onClose={() => setEditing(null)}
          onSaved={(id) => {
            setEditing(null);
            setCat(id);
            load();
          }}
        />
      )}
    </div>
  );
}

/** A new kind of measurement, or an existing one: its name, unit, group and chart. */
function MeasureDialog({ cat, groups, onClose, onSaved }: { cat: MeasureCat | null; groups: readonly string[]; onClose(): void; onSaved(id: string): void }): JSX.Element {
  const [name, setName] = useState(cat?.name ?? "");
  const [unit, setUnit] = useState(cat ? cat.unit : "cm");
  const [group, setGroup] = useState(cat?.group ?? "");
  const [chart, setChart] = useState<MeasureCat["chart"]>(cat?.chart ?? "");
  const [busy, setBusy] = useState(false);
  const listId = useId();

  async function submit(e: FormEvent): Promise<void> {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    const body = { name: name.trim(), unit: unit.trim(), group: group.trim(), chart };
    try {
      const out = cat ? await send<{ id: string }>("PATCH", `/measures/${cat.id}`, body) : await send<{ id: string }>("POST", "/measures", body);
      onSaved(out.id);
    } catch (err) {
      fail(err);
      setBusy(false);
    }
  }

  return (
    <Dialog title={cat ? t("workouts.measures.editTitle") : t("workouts.measures.new")} onClose={onClose} size="s">
      <form className="wo-form" onSubmit={(e) => void submit(e)}>
        <Field label={t("workouts.measures.name")}>{(c) => <input {...c} required data-autofocus maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        <Field label={t("workouts.measures.unit")}>{(c) => <input {...c} maxLength={12} value={unit} onChange={(e) => setUnit(e.target.value)} />}</Field>
        <Field label={t("workouts.measures.group")} hint={t("workouts.measures.groupHint")}>
          {(c) => <input {...c} maxLength={60} list={listId} value={group} onChange={(e) => setGroup(e.target.value)} />}
        </Field>
        <datalist id={listId}>
          {groups.map((g) => (
            <option key={g} value={g} />
          ))}
        </datalist>
        <Field label={t("workouts.measures.chart")}>
          {(c) => (
            <select {...c} value={chart} onChange={(e) => setChart(e.target.value as MeasureCat["chart"])}>
              <option value="">{t("workouts.measures.line")}</option>
              <option value="bar">{t("workouts.measures.bars")}</option>
            </select>
          )}
        </Field>
        <div className="wo-actions">
          <Button onClick={onClose}>{t("workouts.cancel")}</Button>
          <Button type="submit" variant="primary" busy={busy}>
            {t("workouts.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function PhotosView(): JSX.Element {
  const [photos, setPhotos] = useState<Photo[] | null>(null);
  const [day, setDay] = useState(todayIso());
  const [busy, setBusy] = useState(false);
  const [pick, setPick] = useState<string[]>([]);
  const [compare, setCompare] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const load = useCallback(() => {
    get<Photo[]>("/photos").then(setPhotos, fail);
  }, []);
  useEffect(load, [load]);

  async function upload(files: FileList): Promise<void> {
    setBusy(true);
    try {
      for (const f of Array.from(files)) {
        const form = new FormData();
        form.append("file", f);
        form.append("day", day);
        await api.rawRequest(`${W}/photos`, { method: "POST", body: form });
      }
      load();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }

  if (!photos) return <Spinner />;
  const chosen = photos.filter((p) => pick.includes(p.id)).sort((a, b) => a.day.localeCompare(b.day));
  return (
    <div className="wo-stack">
      <div className="wo-card wo-grid">
        <Field label={t("workouts.weight.day")}>{(c) => <input {...c} type="date" value={day} onChange={(e) => setDay(e.target.value)} />}</Field>
        <div className="wo-actions wo-actions-start">
          <Button icon="upload" variant="primary" busy={busy} onClick={() => file.current?.click()}>
            {t("workouts.photos.add")}
          </Button>
          <Button disabled={pick.length !== 2} onClick={() => setCompare(true)}>
            {t("workouts.photos.compare")}
          </Button>
        </div>
        <input
          ref={file}
          type="file"
          accept="image/*"
          multiple
          hidden
          onChange={(e) => {
            const f = e.currentTarget.files;
            if (f?.length) void upload(f);
            e.currentTarget.value = "";
          }}
        />
      </div>
      <p className="muted">{t("workouts.photos.hint")}</p>
      {photos.length === 0 ? (
        <p className="muted">{t("workouts.photos.empty")}</p>
      ) : (
        <ul className="wo-photos">
          {photos.map((p) => (
            <li key={p.id} className={pick.includes(p.id) ? "wo-picked" : undefined}>
              <label>
                <input
                  type="checkbox"
                  checked={pick.includes(p.id)}
                  onChange={(e) => setPick(e.target.checked ? [...pick, p.id].slice(-2) : pick.filter((x) => x !== p.id))}
                />
                <span className="sr-only">{t("workouts.photos.pick", { day: fmt.date(`${p.day}T12:00:00`) })}</span>
                {p.thumb ? <img src={p.thumb} alt="" loading="lazy" /> : <span className="wo-photo-wait">{t("workouts.photos.processing")}</span>}
              </label>
              <span className="muted">
                {fmt.date(`${p.day}T12:00:00`)}
                {p.note && ` · ${p.note}`}
              </span>
              <IconButton
                icon="trash"
                label={t("workouts.photos.remove", { day: fmt.date(`${p.day}T12:00:00`) })}
                onClick={async () => {
                  if (await confirm({ title: t("workouts.photos.removeTitle"), message: t("workouts.photos.removeBody"), confirm: t("workouts.delete"), danger: true }))
                    send("DELETE", `/photos/${p.id}`).then(load, fail);
                }}
              />
            </li>
          ))}
        </ul>
      )}
      {compare && chosen.length === 2 && (
        <Dialog title={t("workouts.photos.compare")} onClose={() => setCompare(false)} size="l">
          <div className="wo-compare-photos">
            {chosen.map((p) => (
              <figure key={p.id}>
                {p.large ? <img src={p.large} alt={t("workouts.photos.of", { day: fmt.date(`${p.day}T12:00:00`) })} /> : null}
                <figcaption>{fmt.date(`${p.day}T12:00:00`)}</figcaption>
              </figure>
            ))}
          </div>
        </Dialog>
      )}
    </div>
  );
}
