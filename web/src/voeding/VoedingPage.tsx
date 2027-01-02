// /sport/voeding (plugin voeding, docs/voeding.md): het tabblad Voeding in Sport, het
// voedingsdeel van wger. /sport/voeding/:view?: dagboek (standaard), plannen, middelen,
// overzicht. Eén chunk.

import { type FormEvent, type JSX, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { errorText, fmt, fold, t } from "../i18n";
import { usePlugins } from "../plugins";
import type { RouteProps } from "../router";
import { SportTabs } from "../sport/SportTabs";
import { Button, IconButton } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { confirm } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { Tabs } from "../ui/Tabs";
import { toast } from "../ui/toast";
import { BarChart } from "../workouts/charts";
import {
  amount,
  convertGoal,
  type Diary,
  type Entry,
  energyShare,
  type Filters,
  type Found,
  fail,
  filtering,
  filterQuery,
  GOAL_UNITS,
  GOALS,
  type Goal,
  type GoalForm,
  type GoalUnit,
  type Goals,
  get,
  goalForm,
  goalGrams,
  goalsBody,
  isoDay,
  type Item,
  MACROS,
  type Macro,
  NO_FILTERS,
  type Overview,
  type Plan,
  passes,
  SCORES,
  scoreOf,
  send,
  shiftDay,
  type Totals,
  typed,
  type WgerResult,
} from "./api";
import "../workouts/workouts.css";
import "./voeding.css";

const TABS = ["", "plannen", "middelen", "overzicht"] as const;
const TAB_LABEL = { "": "diary", plannen: "plans", middelen: "items", overzicht: "overview" } as const;
const MEALS = ["breakfast", "lunch", "dinner", "snack"] as const;

export default function VoedingPage({ params }: RouteProps): JSX.Element {
  const plugins = usePlugins();
  const [wger, setWger] = useState(false);
  const [reload, setReload] = useState(0);
  const view = params.view ?? "";
  const tab = (TABS as readonly string[]).includes(view) ? (view as (typeof TABS)[number]) : "";
  if (plugins !== null && !plugins.has("voeding")) {
    return (
      <main className="wide wo-page">
        <PageTitle>{t("voeding.title")}</PageTitle>
        <EmptyState icon="warning" title={t("voeding.off")} />
      </main>
    );
  }
  let body: JSX.Element;
  if (tab === "plannen") body = <PlansView key={reload} />;
  else if (tab === "middelen") body = <ItemsView key={reload} />;
  else if (tab === "overzicht") body = <OverviewView key={reload} />;
  else body = <DiaryView key={reload} />;
  return (
    <main className="wide wo-page vo-page">
      <PageTitle actions={<Button onClick={() => setWger(true)}>{t("voeding.wger.button")}</Button>}>{t("voeding.title")}</PageTitle>
      <SportTabs current="nutrition" />
      <Tabs
        label={t("shell.nav.sportNutrition")}
        current={tab}
        tabs={TABS.map((x) => ({ id: x, label: t(`voeding.tabs.${TAB_LABEL[x]}`), href: x ? `/sport/voeding/${x}` : "/sport/voeding" }))}
      />
      {body}
      {wger && <WgerDialog onClose={() => setWger(false)} onDone={() => setReload((n) => n + 1)} />}
    </main>
  );
}

function n1(v: number): string {
  return fmt.number(Math.round(v * 10) / 10);
}

function Macros({ totals }: { totals: Totals }): JSX.Element {
  return (
    <span className="muted">
      {t("voeding.macros", { kcal: fmt.number(Math.round(totals.kcal)), p: n1(totals.protein), c: n1(totals.carbs), f: n1(totals.fat) })}
    </span>
  );
}

/** What is known of a food beyond its values: the Nutri-Score, and vegan or vegetarian. */
function Badges({ item }: { item: Pick<Item, "nutriscore" | "vegan" | "vegetarian"> }): JSX.Element | null {
  const score = scoreOf(item.nutriscore);
  const diet = item.vegan === true ? "vegan" : item.vegetarian === true ? "vegetarian" : null;
  if (!score && !diet) return null;
  return (
    <span className="vo-badges">
      {score && (
        <span className={`vo-score vo-score-${score}`}>
          <span className="sr-only">{t("voeding.badges.score", { score: score.toUpperCase() })}</span>
          <span aria-hidden="true">{score.toUpperCase()}</span>
        </span>
      )}
      {diet && <span className="vo-diet">{t(`voeding.badges.${diet}`)}</span>}
    </span>
  );
}

/** The filters of a list of foods. What is not known of a food does not pass a filter. */
function FilterBar({ value, onChange }: { value: Filters; onChange(f: Filters): void }): JSX.Element {
  return (
    <fieldset className="vo-filters">
      <legend className="sr-only">{t("voeding.filters.label")}</legend>
      <label className="wo-check">
        <input type="checkbox" checked={value.vegan} onChange={(e) => onChange({ ...value, vegan: e.target.checked })} />
        {t("voeding.filters.vegan")}
      </label>
      <label className="wo-check">
        <input type="checkbox" checked={value.vegetarian} onChange={(e) => onChange({ ...value, vegetarian: e.target.checked })} />
        {t("voeding.filters.vegetarian")}
      </label>
      <select aria-label={t("voeding.filters.score")} value={value.score} onChange={(e) => onChange({ ...value, score: scoreOf(e.target.value) })}>
        <option value="">{t("voeding.filters.scoreAny")}</option>
        {(["a", "b", "c", "d"] as const).map((s) => (
          <option key={s} value={s}>
            {t(`voeding.filters.scoreUpTo.${s}`)}
          </option>
        ))}
      </select>
    </fieldset>
  );
}

function GoalBars({ totals, goals }: { totals: Totals; goals: Goals | null }): JSX.Element {
  return (
    <ul className="vo-goals">
      {GOALS.map((k) => {
        const goal = goals?.[k] ?? null;
        const v = totals[k] ?? 0;
        const pct = goal ? Math.min(100, (v / goal) * 100) : 0;
        const over = goal !== null && v > goal * 1.05;
        return (
          <li key={k}>
            <span>{t(`voeding.n.${k}`)}</span>
            <span className={`wo-hbar${over ? " vo-over" : ""}`} aria-hidden="true">
              <span style={{ width: `${goal ? pct : 0}%` }} />
            </span>
            <span className="muted">
              {goal ? t("voeding.ofGoal", { v: n1(v), goal: n1(goal), unit: k === "kcal" ? "kcal" : "g" }) : `${n1(v)} ${k === "kcal" ? "kcal" : "g"}`}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function DiaryView(): JSX.Element {
  const [day, setDay] = useState(() => isoDay(new Date()));
  const [d, setD] = useState<Diary | null>(null);
  const [adding, setAdding] = useState<string | null>(null);
  const load = useCallback(() => {
    get<Diary>(`/dagboek?day=${day}`).then(setD, fail);
  }, [day]);
  useEffect(load, [load]);

  async function logMeal(mealId: string): Promise<void> {
    try {
      await send("POST", "/dagboek/maaltijd", { day, meal_id: mealId });
      load();
    } catch (e) {
      fail(e);
    }
  }

  const groups = useMemo(() => {
    const out = new Map<string, Entry[]>();
    for (const e of d?.entries ?? []) {
      const k = e.meal || "";
      out.set(k, [...(out.get(k) ?? []), e]);
    }
    return [...out.entries()];
  }, [d]);

  return (
    <div className="wo-stack">
      <div className="wo-day-head">
        <Button onClick={() => setDay(shiftDay(day, -1))}>{t("voeding.diary.prev")}</Button>
        <input type="date" aria-label={t("voeding.diary.day")} value={day} onChange={(e) => e.target.value && setDay(e.target.value)} />
        <Button onClick={() => setDay(shiftDay(day, 1))}>{t("voeding.diary.next")}</Button>
        <Button variant="primary" onClick={() => setAdding("")}>
          {t("voeding.diary.add")}
        </Button>
      </div>
      {!d ? (
        <Spinner />
      ) : (
        <>
          <section className="wo-card">
            <h2>{t("voeding.diary.totals")}</h2>
            <GoalBars totals={d.totals} goals={d.goals} />
            {!d.goals && <p className="muted">{t("voeding.diary.noGoals")}</p>}
          </section>
          {d.plan && !d.plan.only_log && d.plan.meals.length > 0 && (
            <section className="wo-card">
              <h2>{t("voeding.diary.planned", { plan: d.plan.name })}</h2>
              <ul className="wo-list">
                {d.plan.meals.map((m) => (
                  <li key={m.id} className="wo-row wo-row-inline">
                    <span className="wo-row-title">
                      {m.time && `${m.time} · `}
                      {m.name}
                    </span>
                    <Macros totals={m.totals} />
                    <Button onClick={() => void logMeal(m.id)}>{t("voeding.diary.ate")}</Button>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {groups.length === 0 && <p className="muted">{t("voeding.diary.empty")}</p>}
          {groups.map(([meal, rows]) => (
            <section key={meal} className="wo-card">
              <div className="wo-day-head">
                <h2>{meal || t("voeding.diary.noMeal")}</h2>
                <Macros
                  totals={rows.reduce(
                    (acc, e) => {
                      for (const k of Object.keys(acc) as (keyof Totals)[]) acc[k] += e.totals[k] ?? 0;
                      return acc;
                    },
                    { kcal: 0, protein: 0, carbs: 0, sugar: 0, fat: 0, sat_fat: 0, fiber: 0, salt: 0 } as Totals,
                  )}
                />
                <Button variant="link" onClick={() => setAdding(meal)}>
                  {t("voeding.diary.addHere")}
                </Button>
              </div>
              <ul className="wo-list">
                {rows.map((e) => (
                  <EntryRow key={e.id} e={e} onChanged={load} />
                ))}
              </ul>
            </section>
          ))}
        </>
      )}
      {adding !== null && (
        <AddDialog
          day={day}
          meal={adding}
          meals={d?.plan?.meals.map((m) => m.name) ?? []}
          onClose={() => setAdding(null)}
          onDone={() => {
            setAdding(null);
            load();
          }}
        />
      )}
    </div>
  );
}

function EntryRow({ e, onChanged }: { e: Entry; onChanged(): void }): JSX.Element {
  const [grams, setGrams] = useState(String(e.grams));
  async function saveGrams(): Promise<void> {
    const g = Number(grams.replace(",", "."));
    if (!Number.isFinite(g) || g <= 0 || g === e.grams) return;
    send("PATCH", `/dagboek/${e.id}`, { grams: g }).then(onChanged, fail);
  }
  return (
    <li className="wo-row wo-row-inline">
      <span className="wo-row-title">
        {e.time && <span className="muted">{e.time} </span>}
        {e.item.name}
        {e.item.brand && <span className="muted"> · {e.item.brand}</span>}
      </span>
      <label className="vo-grams">
        <input inputMode="decimal" className="wo-narrow" value={grams} onChange={(x) => setGrams(x.target.value)} onBlur={() => void saveGrams()} />
        <span className="sr-only">{t("voeding.gramsOf", { name: e.item.name })}</span> {t("voeding.g")}
      </label>
      <Macros totals={e.totals} />
      <IconButton icon="trash" label={t("voeding.diary.remove", { name: e.item.name })} onClick={() => send("DELETE", `/dagboek/${e.id}`).then(onChanged, fail)} />
    </li>
  );
}

type Source = "mine" | "off" | "barcode" | "new";

/** Een voedingsmiddel kiezen: uit je lijst, Open Food Facts, met de streepjescode of nieuw. */
function ItemPicker({ onPick }: { onPick(item: Item): void }): JSX.Element {
  const [src, setSrc] = useState<Source>("mine");
  const [q, setQ] = useState("");
  const [mine, setMine] = useState<Item[] | null>(null);
  const [found, setFound] = useState<Found[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  // The number of the latest search: an answer that comes in after a newer search is dropped
  const asked = useRef(0);
  useEffect(() => {
    get<Item[]>("/items?limit=1000").then(setMine, fail);
  }, []);
  const hits = useMemo(() => {
    const f = fold(q.trim());
    return (mine ?? []).filter((i) => (!f || fold(`${i.name} ${i.brand} ${i.barcode}`).includes(f)) && passes(i, filters)).slice(0, 50);
  }, [mine, q, filters]);

  async function searchOff(with_: Filters): Promise<void> {
    if (q.trim().length < 2) return;
    const mine_ = ++asked.current;
    setBusy(true);
    setError(null);
    try {
      const rows = await get<Found[]>(`/zoeken?q=${encodeURIComponent(q.trim())}${filterQuery(with_)}`);
      if (mine_ === asked.current) setFound(rows);
    } catch (err) {
      if (mine_ === asked.current) setError(errorText(err));
    } finally {
      if (mine_ === asked.current) setBusy(false);
    }
  }

  /** A filter narrows your own list at once; Open Food Facts is asked again when it was
   *  searched before (the filter is applied on what comes back from there). */
  function filter(next: Filters): void {
    setFilters(next);
    if (src === "off" && found !== null) void searchOff(next);
  }

  async function keep(f: Found): Promise<void> {
    try {
      onPick(await send<Item>("POST", "/items", { ...f, favorite: false }));
    } catch (e) {
      fail(e);
    }
  }

  async function byCode(code: string): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      onPick(await get<Item>(`/barcode/${encodeURIComponent(code)}`));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="wo-stack">
      <Tabs
        label={t("voeding.pick.title")}
        current={src}
        onSelect={(x) => setSrc(x as Source)}
        tabs={(["mine", "off", "barcode", "new"] as const).map((x) => ({ id: x, label: t(`voeding.pick.${x}`) }))}
      />
      {(src === "mine" || src === "off") && (
        <form
          className="wo-picker-filters"
          onSubmit={(e) => {
            e.preventDefault();
            if (src === "off") void searchOff(filters);
          }}
        >
          <input type="search" data-autofocus aria-label={t("voeding.pick.search")} placeholder={t("voeding.pick.search")} value={q} onChange={(e) => setQ(e.target.value)} />
          {src === "off" && (
            <Button type="submit" busy={busy}>
              {t("voeding.pick.go")}
            </Button>
          )}
          <FilterBar value={filters} onChange={filter} />
        </form>
      )}
      {error && <p className="field-error">{error}</p>}
      {src === "mine" &&
        (!mine ? (
          <Spinner />
        ) : hits.length === 0 ? (
          <p className="muted">{filtering(filters) ? t("voeding.filters.none") : t("voeding.pick.noneMine")}</p>
        ) : (
          <ul className="wo-list vo-pick">
            {hits.map((i) => (
              <li key={i.id}>
                <button type="button" className="vo-pick-row" onClick={() => onPick(i)}>
                  <span>
                    {i.favorite && "★ "}
                    {i.name}
                    {i.brand && <span className="muted"> · {i.brand}</span>}
                    <Badges item={i} />
                  </span>
                  <Macros totals={amount(i, 100)} />
                </button>
              </li>
            ))}
          </ul>
        ))}
      {src === "off" && found && (
        <ul className="wo-list vo-pick">
          {found.length === 0 && <li className="muted">{filtering(filters) ? t("voeding.filters.noneOff") : t("voeding.pick.noneOff")}</li>}
          {found.map((f) => (
            <li key={`${f.barcode}-${f.name}`}>
              <button type="button" className="vo-pick-row" onClick={() => void keep(f)}>
                <span>
                  {f.name}
                  {f.brand && <span className="muted"> · {f.brand}</span>}
                  <Badges item={f} />
                </span>
                <Macros totals={amount(f, 100)} />
              </button>
            </li>
          ))}
        </ul>
      )}
      {src === "off" && <p className="muted">{t("voeding.pick.offHint")}</p>}
      {src === "barcode" && <BarcodeInput busy={busy} onCode={(c) => void byCode(c)} />}
      {src === "new" && <ItemForm item={null} onSaved={onPick} />}
    </div>
  );
}

interface Detector {
  detect(source: HTMLVideoElement): Promise<{ rawValue: string }[]>;
}

function BarcodeInput({ busy, onCode }: { busy: boolean; onCode(code: string): void }): JSX.Element {
  const [code, setCode] = useState("");
  const [scanning, setScanning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const video = useRef<HTMLVideoElement>(null);
  const Ctor = (window as unknown as { BarcodeDetector?: new (o: { formats: string[] }) => Detector }).BarcodeDetector;

  useEffect(() => {
    if (!scanning || !Ctor) return;
    let stream: MediaStream | null = null;
    let stop = false;
    const detector = new Ctor({ formats: ["ean_13", "ean_8", "upc_a", "upc_e"] });
    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
        const v = video.current;
        if (!v) return;
        v.srcObject = stream;
        await v.play();
        while (!stop) {
          const hits = await detector.detect(v).catch(() => []);
          const first = hits[0]?.rawValue;
          if (first && /^[0-9]{6,14}$/.test(first)) {
            setScanning(false);
            onCode(first);
            return;
          }
          await new Promise((r) => setTimeout(r, 250));
        }
      } catch {
        setError(t("voeding.barcode.noCamera"));
        setScanning(false);
      }
    })();
    return () => {
      stop = true;
      for (const tr of stream?.getTracks() ?? []) tr.stop();
    };
  }, [scanning, Ctor, onCode]);

  return (
    <div className="wo-stack">
      {Ctor ? (
        <Button variant="primary" icon="camera" onClick={() => setScanning(!scanning)}>
          {scanning ? t("voeding.barcode.stop") : t("voeding.barcode.scan")}
        </Button>
      ) : (
        <p className="muted">{t("voeding.barcode.unsupported")}</p>
      )}
      {scanning && <video ref={video} className="vo-video" muted playsInline />}
      {error && <p className="field-error">{error}</p>}
      <form
        className="wo-picker-filters"
        onSubmit={(e) => {
          e.preventDefault();
          if (/^[0-9]{6,14}$/.test(code.trim())) onCode(code.trim());
        }}
      >
        <input inputMode="numeric" aria-label={t("voeding.barcode.code")} placeholder={t("voeding.barcode.code")} value={code} onChange={(e) => setCode(e.target.value)} />
        <Button type="submit" busy={busy}>
          {t("voeding.pick.go")}
        </Button>
      </form>
    </div>
  );
}

function AddDialog({ day, meal, meals, onClose, onDone }: { day: string; meal: string; meals: string[]; onClose(): void; onDone(): void }): JSX.Element {
  const [item, setItem] = useState<Item | null>(null);
  const [qty, setQty] = useState("100");
  const [portion, setPortion] = useState(false);
  // Zonder maaltijd: die van het uur (ontbijt tot half elf, middag tot drie, avond tot negen)
  const [m, setM] = useState(() => {
    if (meal) return meal;
    const h = new Date().getHours() + new Date().getMinutes() / 60;
    const k = h < 10.5 ? "breakfast" : h < 15 ? "lunch" : h >= 17 && h < 21 ? "dinner" : "snack";
    return t(`voeding.meals.${k}`);
  });
  const [time, setTime] = useState(() => new Date().toTimeString().slice(0, 5));
  const [busy, setBusy] = useState(false);
  const options = [...new Set([...meals, ...MEALS.map((x) => t(`voeding.meals.${x}`))])];
  const q = Number(qty.replace(",", "."));
  const grams = item && portion && item.unit_g ? q * item.unit_g : q;

  async function save(e: FormEvent): Promise<void> {
    e.preventDefault();
    if (!item || !Number.isFinite(grams) || grams <= 0) return;
    setBusy(true);
    try {
      await send("POST", "/dagboek", { day, time, meal: m, item_id: item.id, grams: Math.round(grams * 10) / 10, note: "" });
      onDone();
    } catch (err) {
      fail(err);
      setBusy(false);
    }
  }

  return (
    <Dialog title={t("voeding.diary.add")} onClose={onClose} size="m">
      {!item ? (
        <ItemPicker
          onPick={(i) => {
            setItem(i);
            if (i.unit_g) {
              setPortion(true);
              setQty("1");
            }
          }}
        />
      ) : (
        <form className="wo-form" onSubmit={(e) => void save(e)}>
          <p>
            <strong>{item.name}</strong>
            {item.brand && <span className="muted"> · {item.brand}</span>}
          </p>
          <div className="wo-grid">
            <Field label={portion ? t("voeding.add.portions", { unit: item.unit_name || t("voeding.add.portion") }) : t("voeding.add.grams")}>
              {(c) => <input {...c} data-autofocus inputMode="decimal" required value={qty} onChange={(e) => setQty(e.target.value)} />}
            </Field>
            {item.unit_g && (
              <label className="wo-check">
                <input
                  type="checkbox"
                  checked={portion}
                  onChange={(e) => {
                    setPortion(e.target.checked);
                    setQty(e.target.checked ? "1" : String(item.unit_g));
                  }}
                />
                {t("voeding.add.usePortion", { g: fmt.number(item.unit_g) })}
              </label>
            )}
            <Field label={t("voeding.add.meal")}>
              {(c) => (
                <>
                  <input {...c} list="vo-meals" value={m} maxLength={60} onChange={(e) => setM(e.target.value)} />
                  <datalist id="vo-meals">
                    {options.map((o) => (
                      <option key={o} value={o} />
                    ))}
                  </datalist>
                </>
              )}
            </Field>
            <Field label={t("voeding.add.time")}>{(c) => <input {...c} type="time" value={time} onChange={(e) => setTime(e.target.value)} />}</Field>
          </div>
          {Number.isFinite(grams) && grams > 0 && (
            <p>
              {t("voeding.add.gramsTotal", { g: n1(grams) })} · <Macros totals={amount(item, grams)} />
            </p>
          )}
          <div className="wo-actions">
            <Button onClick={() => setItem(null)}>{t("voeding.add.another")}</Button>
            <Button type="submit" variant="primary" busy={busy}>
              {t("voeding.add.save")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

const FIELDS = [
  ["kcal", "kcal"],
  ["protein", "g"],
  ["carbs", "g"],
  ["sugar", "g"],
  ["fat", "g"],
  ["sat_fat", "g"],
  ["fiber", "g"],
  ["salt", "g"],
] as const;

function yesNo(v: boolean | null | undefined): string {
  return v === true ? "yes" : v === false ? "no" : "";
}

function ItemForm({ item, onSaved }: { item: Item | null; onSaved(i: Item): void }): JSX.Element {
  const [f, setF] = useState<Record<string, string>>(() => {
    const out: Record<string, string> = {
      name: item?.name ?? "",
      brand: item?.brand ?? "",
      barcode: item?.barcode ?? "",
      unit_name: item?.unit_name ?? "",
      unit_g: item?.unit_g ? String(item.unit_g) : "",
      nutriscore: scoreOf(item?.nutriscore),
      vegan: yesNo(item?.vegan),
      vegetarian: yesNo(item?.vegetarian),
    };
    for (const [k] of FIELDS) out[k] = item && item[k] !== null ? String(item[k]) : "";
    return out;
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const num = typed;

  /** What is vegan is vegetarian too, and what is not vegetarian is not vegan. */
  function setDiet(key: "vegan" | "vegetarian", v: string): void {
    const next = { ...f, [key]: v };
    if (key === "vegan" && v === "yes") next.vegetarian = "yes";
    if (key === "vegetarian" && v === "no") next.vegan = "no";
    setF(next);
  }

  async function save(e: FormEvent): Promise<void> {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body: Record<string, unknown> = {
      name: f.name?.trim(),
      brand: f.brand?.trim() ?? "",
      barcode: f.barcode?.trim() ?? "",
      unit_name: f.unit_name?.trim() ?? "",
      unit_g: num(f.unit_g) || null,
      nutriscore: scoreOf(f.nutriscore),
      vegan: f.vegan === "yes" ? true : f.vegan === "no" ? false : null,
      vegetarian: f.vegetarian === "yes" ? true : f.vegetarian === "no" ? false : null,
    };
    for (const [k] of FIELDS) body[k] = ["kcal", "protein", "carbs", "fat"].includes(k) ? (num(f[k]) ?? 0) : num(f[k]);
    try {
      onSaved(item ? await send<Item>("PATCH", `/items/${item.id}`, body) : await send<Item>("POST", "/items", body));
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  const input = (k: string, label: string, mode: "text" | "decimal" | "numeric" = "decimal", required = false) => (
    <Field key={k} label={label}>
      {(c) => <input {...c} inputMode={mode} required={required} value={f[k] ?? ""} onChange={(e) => setF({ ...f, [k]: e.target.value })} />}
    </Field>
  );
  return (
    <form className="wo-form" onSubmit={(e) => void save(e)}>
      <div className="wo-grid">
        {input("name", t("voeding.item.name"), "text", true)}
        {input("brand", t("voeding.item.brand"), "text")}
        {input("barcode", t("voeding.item.barcode"), "numeric")}
      </div>
      <h3>{t("voeding.item.per100")}</h3>
      <div className="wo-grid">{FIELDS.map(([k, u]) => input(k, `${t(`voeding.n.${k}`)} (${u})`, "decimal", k === "kcal"))}</div>
      <div className="wo-grid">
        {input("unit_name", t("voeding.item.unitName"), "text")}
        {input("unit_g", t("voeding.item.unitG"))}
      </div>
      <div className="wo-grid">
        <Field label={t("voeding.item.nutriscore")}>
          {(c) => (
            <select {...c} value={f.nutriscore ?? ""} onChange={(e) => setF({ ...f, nutriscore: e.target.value })}>
              <option value="">{t("voeding.item.unknown")}</option>
              {SCORES.map((x) => (
                <option key={x} value={x}>
                  {x.toUpperCase()}
                </option>
              ))}
            </select>
          )}
        </Field>
        {(["vegan", "vegetarian"] as const).map((k) => (
          <Field key={k} label={t(`voeding.item.${k}`)}>
            {(c) => (
              <select {...c} value={f[k] ?? ""} onChange={(e) => setDiet(k, e.target.value)}>
                <option value="">{t("voeding.item.unknown")}</option>
                <option value="yes">{t("voeding.item.yes")}</option>
                <option value="no">{t("voeding.item.no")}</option>
              </select>
            )}
          </Field>
        ))}
      </div>
      {error && <p className="field-error">{error}</p>}
      <div className="wo-actions">
        <Button type="submit" variant="primary" busy={busy}>
          {t("voeding.save")}
        </Button>
      </div>
    </form>
  );
}

function ItemsView(): JSX.Element {
  const [items, setItems] = useState<Item[] | null>(null);
  const [q, setQ] = useState("");
  const [editing, setEditing] = useState<Item | "new" | null>(null);
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const load = useCallback(() => {
    get<Item[]>("/items?limit=5000").then(setItems, fail);
  }, []);
  useEffect(load, [load]);
  if (!items) return <Spinner />;
  const f = fold(q.trim());
  const shown = items.filter((i) => (!f || fold(`${i.name} ${i.brand} ${i.barcode}`).includes(f)) && passes(i, filters));

  async function remove(i: Item): Promise<void> {
    try {
      await send("DELETE", `/items/${i.id}`);
      load();
    } catch (e) {
      const used = (e as { params?: { n?: number } }).params?.n;
      if (used && (await confirm({ title: t("voeding.item.inUseTitle", { name: i.name }), message: t("voeding.item.inUseBody", { n: used }), confirm: t("voeding.delete"), danger: true })))
        send("DELETE", `/items/${i.id}?force=true`).then(load, fail);
      else if (!used) fail(e);
    }
  }

  return (
    <div className="wo-stack">
      <div className="wo-picker-filters">
        <input type="search" aria-label={t("voeding.pick.search")} placeholder={t("voeding.pick.search")} value={q} onChange={(e) => setQ(e.target.value)} />
        <Button variant="primary" onClick={() => setEditing("new")}>
          {t("voeding.item.new")}
        </Button>
        <FilterBar value={filters} onChange={setFilters} />
      </div>
      {shown.length === 0 ? (
        <p className="muted">{items.length === 0 ? t("voeding.item.empty") : filtering(filters) ? t("voeding.filters.none") : t("voeding.item.noHits")}</p>
      ) : (
        <section className="wo-card">
          <ul className="wo-list">
            {shown.map((i) => (
              <li key={i.id} className="wo-row wo-row-inline">
                <IconButton
                  icon="star"
                  className={i.favorite ? "vo-fav" : undefined}
                  label={i.favorite ? t("voeding.item.unfav", { name: i.name }) : t("voeding.item.fav", { name: i.name })}
                  pressed={i.favorite}
                  onClick={() => send("PATCH", `/items/${i.id}`, { favorite: !i.favorite }).then(load, fail)}
                />
                <span className="wo-row-title">
                  {i.name}
                  {i.brand && <span className="muted"> · {i.brand}</span>}
                  <Badges item={i} />
                </span>
                <Macros totals={amount(i, 100)} />
                <span className="muted">{t(`voeding.source.${i.source}`)}</span>
                <Button variant="link" onClick={() => setEditing(i)}>
                  {t("voeding.edit")}
                </Button>
                <IconButton icon="trash" label={t("voeding.item.remove", { name: i.name })} onClick={() => void remove(i)} />
              </li>
            ))}
          </ul>
        </section>
      )}
      {editing && (
        <Dialog title={editing === "new" ? t("voeding.item.new") : t("voeding.item.edit")} onClose={() => setEditing(null)} size="m">
          <ItemForm
            item={editing === "new" ? null : editing}
            onSaved={() => {
              setEditing(null);
              load();
            }}
          />
        </Dialog>
      )}
    </div>
  );
}

function isMacro(k: Goal): k is Macro {
  return (MACROS as readonly string[]).includes(k);
}

/** "kcal" or "g" after a goal or a total. */
function unitOf(k: Goal): string {
  return k === "kcal" ? t("voeding.kcal") : t("voeding.g");
}

/** One goal of a plan as text: "Eiwit 160 g (2 g/kg)". A goal in % or g/kg that cannot be
 *  worked out yet (no energy goal, never weighed) shows only what was asked. */
function goalText(p: Plan, k: Goal): string | null {
  const other = isMacro(k) ? p.goal_units?.[k] : undefined;
  const asked = other ? t(`voeding.goalAs.${other.unit}`, { v: n1(other.value) }) : null;
  const g = p.goals[k];
  if (g === null) return asked ? `${t(`voeding.n.${k}`)} ${asked}` : null;
  return `${t(`voeding.n.${k}`)} ${n1(g)} ${unitOf(k)}${asked ? ` (${asked})` : ""}`;
}

function period(p: Plan): string {
  const from = p.start ? t("voeding.plan.from", { day: fmt.date(`${p.start}T12:00:00`) }) : t("voeding.plan.always");
  return p.end ? `${from} · ${t("voeding.plan.until", { day: fmt.date(`${p.end}T12:00:00`) })}` : from;
}

/** A plan on paper: the goals, every meal with what is in it and the totals. It is only there
 *  while printing (voeding.css hides the rest of the page then). */
function PlanSheet({ plan }: { plan: Plan }): JSX.Element {
  const goals = GOALS.map((k) => goalText(plan, k)).filter((x): x is string => x !== null);
  const cols = ["kcal", "protein", "carbs", "fat"] as const;
  const cells = (totals: Totals) => cols.map((k) => <td key={k}>{k === "kcal" ? fmt.number(Math.round(totals[k])) : n1(totals[k])}</td>);
  return (
    <article className="vo-sheet">
      <h1>{plan.name}</h1>
      <p>{period(plan)}</p>
      <h2>{t("voeding.plan.goals")}</h2>
      <p>{goals.length > 0 ? goals.join(" · ") : t("voeding.plan.noGoals")}</p>
      {plan.meals.length > 0 && (
        <table>
          <thead>
            <tr>
              <th scope="col">{t("voeding.sheet.food")}</th>
              <th scope="col">{t("voeding.sheet.amount")}</th>
              {cols.map((k) => (
                <th key={k} scope="col">
                  {t(`voeding.n.${k}`)} ({unitOf(k)})
                </th>
              ))}
            </tr>
          </thead>
          {plan.meals.map((m) => (
            <tbody key={m.id}>
              <tr className="vo-sheet-meal">
                <th scope="rowgroup" colSpan={2}>
                  {m.time && `${m.time} · `}
                  {m.name}
                </th>
                {cells(m.totals)}
              </tr>
              {m.items.map((x, i) => (
                <tr key={`${x.item.id}-${i}`}>
                  <td>
                    {x.item.name}
                    {x.item.brand && ` · ${x.item.brand}`}
                  </td>
                  <td>
                    {n1(x.grams)} {t("voeding.g")}
                  </td>
                  {cells(amount(x.item, x.grams))}
                </tr>
              ))}
            </tbody>
          ))}
          <tfoot>
            <tr>
              <th scope="row" colSpan={2}>
                {t("voeding.sheet.total")}
              </th>
              {cells(plan.totals)}
            </tr>
          </tfoot>
        </table>
      )}
    </article>
  );
}

function PlansView(): JSX.Element {
  const [plans, setPlans] = useState<Plan[] | null>(null);
  const [editing, setEditing] = useState<Plan | "new" | null>(null);
  // The plan that is being printed: a new object for every press, so the same plan prints again
  const [sheet, setSheet] = useState<{ plan: Plan } | null>(null);
  const load = useCallback(() => {
    get<Plan[]>("/plans").then(setPlans, fail);
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    if (!sheet) return;
    const done = () => setSheet(null);
    window.addEventListener("afterprint", done);
    // After the sheet is in the page
    const timer = window.setTimeout(() => window.print(), 0);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("afterprint", done);
    };
  }, [sheet]);

  async function copy(p: Plan): Promise<void> {
    try {
      const made = await send<Plan>("POST", `/plans/${p.id}/copy`);
      toast(t("voeding.plan.copied", { name: made.name }));
      load();
    } catch (e) {
      fail(e);
    }
  }

  if (!plans) return <Spinner />;
  return (
    <div className="wo-stack">
      <div className="wo-actions wo-actions-start">
        <Button variant="primary" onClick={() => setEditing("new")}>
          {t("voeding.plan.new")}
        </Button>
      </div>
      {plans.length === 0 && <p className="muted">{t("voeding.plan.empty")}</p>}
      <ul className="wo-cards">
        {plans.map((p) => (
          <li key={p.id} className="wo-card">
            <h2>{p.name}</h2>
            <div className="wo-actions wo-actions-start">
              <Button variant="link" onClick={() => setEditing(p)}>
                {t("voeding.edit")}
              </Button>
              <Button variant="link" onClick={() => void copy(p)}>
                {t("voeding.plan.copy")}
              </Button>
              <Button variant="link" onClick={() => setSheet({ plan: p })}>
                {t("voeding.plan.print")}
              </Button>
            </div>
            <p className="muted">
              {period(p)}
              {p.only_log && ` · ${t("voeding.plan.onlyLog")}`}
            </p>
            <p>
              {GOALS.map((k) => goalText(p, k))
                .filter((x) => x !== null)
                .join(" · ") || t("voeding.plan.noGoals")}
            </p>
            {p.meals.map((m) => (
              <p key={m.id} className="wo-row-sub">
                <strong>
                  {m.time && `${m.time} `}
                  {m.name}:{" "}
                </strong>
                {m.items.map((x) => `${x.item.name} ${n1(x.grams)} g`).join(", ") || "–"}
              </p>
            ))}
            {p.meals.length > 0 && <Macros totals={p.totals} />}
          </li>
        ))}
      </ul>
      {editing && (
        <PlanDialog
          plan={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            load();
          }}
        />
      )}
      {sheet && createPortal(<PlanSheet plan={sheet.plan} />, document.body)}
    </div>
  );
}

interface MealForm {
  name: string;
  time: string;
  items: { item: Item; grams: number }[];
}

function PlanDialog({ plan, onClose, onSaved }: { plan: Plan | null; onClose(): void; onSaved(): void }): JSX.Element {
  const [name, setName] = useState(plan?.name ?? "");
  const [goals, setGoals] = useState<GoalForm>(() => goalForm(plan));
  // The latest body weight (kg), for a goal per kg: undefined until it is known
  const [weight, setWeight] = useState<number | null | undefined>(undefined);
  const [onlyLog, setOnlyLog] = useState(plan?.only_log ?? false);
  const [start, setStart] = useState(plan?.start ?? "");
  const [end, setEnd] = useState(plan?.end ?? "");
  const [meals, setMeals] = useState<MealForm[]>(() => plan?.meals.map((m) => ({ name: m.name, time: m.time, items: m.items })) ?? []);
  const [pickFor, setPickFor] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const total = meals.flatMap((m) => m.items).reduce((s, x) => s + amount(x.item, x.grams).kcal, 0);
  const kcal = typed(goals.kcal.value);
  const share = energyShare(goals, weight ?? null);
  useEffect(() => {
    get<{ weight: number | null }>("/gewicht").then(
      (r) => setWeight(r.weight),
      () => setWeight(null),
    );
  }, []);

  /** Under a goal in % or g/kg: the grams it comes to now, or what is missing to work it out. */
  function worked(k: Macro): string | undefined {
    const f = goals[k];
    if (f.unit === "g" || typed(f.value) === null) return undefined;
    const grams = goalGrams(k, f.unit, typed(f.value), kcal, weight ?? null);
    if (f.unit === "pct") return grams === null ? t("voeding.plan.needKcal") : t("voeding.plan.grams", { g: n1(grams) });
    if (weight === undefined) return undefined;
    return grams === null ? t("voeding.plan.needWeight") : t("voeding.plan.gramsAt", { g: n1(grams), kg: n1(weight ?? 0) });
  }

  async function save(e: FormEvent): Promise<void> {
    e.preventDefault();
    setBusy(true);
    const body = {
      name: name.trim(),
      ...goalsBody(goals),
      only_log: onlyLog,
      start: start || null,
      end: end || null,
      meals: meals.map((m) => ({ name: m.name, time: m.time, items: m.items.map((x) => ({ item_id: x.item.id, grams: x.grams })) })),
    };
    try {
      if (plan) await send("PUT", `/plans/${plan.id}`, body);
      else await send("POST", "/plans", body);
      onSaved();
    } catch (err) {
      fail(err);
      setBusy(false);
    }
  }

  async function remove(): Promise<void> {
    if (!plan || !(await confirm({ title: t("voeding.plan.deleteTitle"), message: t("voeding.plan.deleteBody"), confirm: t("voeding.delete"), danger: true }))) return;
    send("DELETE", `/plans/${plan.id}`).then(onSaved, fail);
  }

  const setMeal = (i: number, p: Partial<MealForm>) => setMeals(meals.map((m, j) => (j === i ? { ...m, ...p } : m)));
  return (
    <Dialog title={plan ? t("voeding.plan.edit") : t("voeding.plan.new")} onClose={onClose} size="l">
      {pickFor !== null ? (
        <ItemPicker
          onPick={(item) => {
            const m = meals[pickFor];
            if (m) setMeal(pickFor, { items: [...m.items, { item, grams: item.unit_g ?? 100 }] });
            setPickFor(null);
          }}
        />
      ) : (
        <form className="wo-form" onSubmit={(e) => void save(e)}>
          <div className="wo-grid wo-entry">
            <Field label={t("voeding.plan.name")}>{(c) => <input {...c} data-autofocus required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
            <Field label={t("voeding.plan.start")}>{(c) => <input {...c} type="date" value={start} onChange={(e) => setStart(e.target.value)} />}</Field>
            <Field label={t("voeding.plan.end")}>{(c) => <input {...c} type="date" value={end} onChange={(e) => setEnd(e.target.value)} />}</Field>
            <label className="wo-check">
              <input type="checkbox" checked={onlyLog} onChange={(e) => setOnlyLog(e.target.checked)} />
              {t("voeding.plan.onlyLog")}
            </label>
          </div>
          <h3>{t("voeding.plan.goals")}</h3>
          <div className="wo-grid wo-entry vo-goal-grid">
            {GOALS.map((k) => {
              const f = goals[k];
              const unit = k === "kcal" ? t("voeding.kcal") : t(`voeding.goalUnit.${f.unit}`);
              return (
                <Field key={k} label={`${t(`voeding.n.${k}`)} (${unit})`} hint={isMacro(k) ? worked(k) : undefined}>
                  {(c) => {
                    const input = <input {...c} inputMode="decimal" value={f.value} onChange={(e) => setGoals({ ...goals, [k]: { ...f, value: e.target.value } })} />;
                    if (!isMacro(k)) return input;
                    return (
                      <span className="vo-goal">
                        {input}
                        <select
                          aria-label={t("voeding.plan.unitOf", { name: t(`voeding.n.${k}`) })}
                          value={f.unit}
                          onChange={(e) => setGoals({ ...goals, [k]: convertGoal(k, f, e.target.value as GoalUnit, kcal, weight ?? null) })}
                        >
                          {GOAL_UNITS.map((u) => (
                            <option key={u} value={u}>
                              {t(`voeding.goalUnits.${u}`)}
                            </option>
                          ))}
                        </select>
                      </span>
                    );
                  }}
                </Field>
              );
            })}
          </div>
          {share !== null && <p className={share > 100 ? "field-error" : "muted"}>{share > 100 ? t("voeding.plan.shareOver", { n: share }) : t("voeding.plan.share", { n: share })}</p>}
          <p className="muted">{t("voeding.plan.unitsHint")}</p>
          <p className="muted">{t("voeding.plan.goalsHint")}</p>
          {!onlyLog && (
            <>
              <h3>{t("voeding.plan.meals")}</h3>
              {meals.map((m, i) => (
                <section key={i} className="wo-card">
                  <div className="wo-grid">
                    <Field label={t("voeding.add.meal")}>{(c) => <input {...c} maxLength={60} value={m.name} onChange={(e) => setMeal(i, { name: e.target.value })} />}</Field>
                    <Field label={t("voeding.add.time")}>{(c) => <input {...c} type="time" value={m.time} onChange={(e) => setMeal(i, { time: e.target.value })} />}</Field>
                  </div>
                  <ul className="wo-list">
                    {m.items.map((x, j) => (
                      <li key={`${x.item.id}-${j}`} className="wo-row wo-row-inline">
                        <span className="wo-row-title">{x.item.name}</span>
                        <label className="vo-grams">
                          <input
                            inputMode="decimal"
                            className="wo-narrow"
                            value={x.grams}
                            onChange={(e) => {
                              const g = Number(e.target.value.replace(",", "."));
                              setMeal(i, { items: m.items.map((y, k) => (k === j ? { ...y, grams: Number.isFinite(g) && g > 0 ? g : y.grams } : y)) });
                            }}
                          />
                          <span className="sr-only">{t("voeding.gramsOf", { name: x.item.name })}</span> {t("voeding.g")}
                        </label>
                        <Macros totals={amount(x.item, x.grams)} />
                        <IconButton icon="trash" label={t("voeding.diary.remove", { name: x.item.name })} onClick={() => setMeal(i, { items: m.items.filter((_, k) => k !== j) })} />
                      </li>
                    ))}
                  </ul>
                  <div className="wo-actions wo-actions-start">
                    <Button variant="link" onClick={() => setPickFor(i)}>
                      {t("voeding.plan.addItem")}
                    </Button>
                    <Button variant="link" onClick={() => setMeals(meals.filter((_, k) => k !== i))}>
                      {t("voeding.plan.removeMeal")}
                    </Button>
                  </div>
                </section>
              ))}
              <div className="wo-actions wo-actions-start">
                <Button onClick={() => setMeals([...meals, { name: t(`voeding.meals.${MEALS[Math.min(meals.length, 3)] ?? "snack"}`), time: "", items: [] }])}>
                  {t("voeding.plan.addMeal")}
                </Button>
              </div>
              {meals.length > 0 && <p className="muted">{t("voeding.plan.total", { kcal: fmt.number(Math.round(total)) })}</p>}
            </>
          )}
          <div className="wo-actions">
            {plan && (
              <Button variant="danger" onClick={() => void remove()}>
                {t("voeding.delete")}
              </Button>
            )}
            <Button onClick={onClose}>{t("voeding.cancel")}</Button>
            <Button type="submit" variant="primary" busy={busy}>
              {t("voeding.save")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

function OverviewView(): JSX.Element {
  const [days, setDays] = useState(30);
  const [ov, setOv] = useState<Overview | null>(null);
  useEffect(() => {
    get<Overview>(`/overzicht?days=${days}`).then(setOv, fail);
  }, [days]);
  if (!ov) return <Spinner />;
  const label = (d: string) => fmt.date(`${d}T12:00:00`);
  return (
    <div className="wo-stack">
      <div className="wo-day-head">
        <select aria-label={t("voeding.overview.period")} value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {[7, 30, 90, 365].map((n) => (
            <option key={n} value={n}>
              {t("voeding.overview.lastDays", { n })}
            </option>
          ))}
        </select>
      </div>
      {ov.days.length === 0 ? (
        <p className="muted">{t("voeding.overview.empty")}</p>
      ) : (
        <>
          {ov.average && (
            <section className="wo-card">
              <h2>{t("voeding.overview.average")}</h2>
              <GoalBars totals={ov.average} goals={ov.goals} />
            </section>
          )}
          <BarChart
            title={t("voeding.overview.kcal")}
            rows={ov.days.map((d) => ({ key: d.day, label: label(d.day), value: d.kcal, text: `${fmt.number(Math.round(d.kcal))} kcal` }))}
          />
        </>
      )}
    </div>
  );
}

function WgerDialog({ onClose, onDone }: { onClose(): void; onDone(): void }): JSX.Element {
  const [url, setUrl] = useState("");
  const [key, setKey] = useState("");
  const [refresh, setRefresh] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<WgerResult | null>(null);

  // The address an admin set for everyone (Beheer → Plugins) is filled in already
  useEffect(() => {
    get<{ url: string }>("/overnemen/wger").then(
      (r) => {
        if (r.url) setUrl((cur) => cur || r.url);
      },
      () => {},
    );
  }, []);

  async function run(e: FormEvent): Promise<void> {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setResult(await send<WgerResult>("POST", "/overnemen/wger", { url: url.trim(), key: key.trim(), refresh }));
      setKey("");
      onDone();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog title={t("voeding.wger.title")} onClose={onClose} size="m">
      {result ? (
        <div className="wo-form">
          <table className="wo-compare">
            <thead>
              <tr>
                <th scope="col">{t("voeding.wger.what")}</th>
                <th scope="col">{t("voeding.wger.inWger")}</th>
                <th scope="col">{t("voeding.wger.here")}</th>
              </tr>
            </thead>
            <tbody>
              {(
                [
                  ["plans", result.plans],
                  ["meals", result.meals],
                  ["log", result.log],
                ] as const
              ).map(([k, n]) => (
                <tr key={k}>
                  <th scope="row">{t(`voeding.wger.kind.${k}`)}</th>
                  <td>{result.source[k] ?? "–"}</td>
                  <td>{n}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted">{t("voeding.wger.compareHint")}</p>
          <ul className="wo-notes muted">
            <li>{t("voeding.wger.items", { n: result.items })}</li>
            {(result.refreshed ?? 0) > 0 && <li>{t("voeding.wger.refreshed", { n: result.refreshed ?? 0 })}</li>}
            {result.skipped > 0 && <li>{t("voeding.wger.skipped", { n: result.skipped })}</li>}
          </ul>
          <div className="wo-actions">
            <Button variant="primary" onClick={onClose}>
              {t("voeding.close")}
            </Button>
          </div>
        </div>
      ) : (
        <form className="wo-form" onSubmit={(e) => void run(e)}>
          <p className="muted">{t("voeding.wger.intro")}</p>
          <Field label={t("voeding.wger.url")} hint={t("voeding.wger.urlHint")}>
            {(c) => <input {...c} type="url" required data-autofocus value={url} onChange={(e) => setUrl(e.target.value)} placeholder={t("voeding.wger.urlPlaceholder")} />}
          </Field>
          <Field label={t("voeding.wger.key")} hint={t("voeding.wger.keyHint")} error={error}>
            {(c) => <input {...c} type="password" required autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} />}
          </Field>
          <label className="wo-check">
            <input type="checkbox" checked={refresh} onChange={(e) => setRefresh(e.target.checked)} />
            {t("voeding.wger.refresh")}
          </label>
          <p className="muted">{t("voeding.wger.refreshHint")}</p>
          <div className="wo-actions">
            <Button onClick={onClose}>{t("voeding.cancel")}</Button>
            <Button type="submit" variant="primary" busy={busy}>
              {t("voeding.wger.go")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}
