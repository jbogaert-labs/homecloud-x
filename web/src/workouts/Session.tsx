// Een training: de lijst-regel, starten (leeg of vanuit een dag van een schema), bijhouden (sets
// per oefening, met wat je vorige keer deed; slaat vanzelf op) en overnemen uit wger.
//
// A set shows every value it holds, has a kind (warm-up, drop set, ...) and a weight in kg/lb,
// plates or a speed. An open training keeps working without a connection (offline.ts).

import { type FormEvent, type JSX, useCallback, useEffect, useRef, useState } from "react";
import { useCurrentUser } from "../currentUser";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { navigate } from "../router";
import { Button, IconButton } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { confirm } from "../ui/dialogs";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import {
  DAY_TYPES,
  type DayType,
  type Exercise,
  exerciseName,
  fail,
  get,
  groupSets,
  IMPRESSION,
  type NewRecord,
  type PlanLine,
  type Routine,
  SET_TYPES,
  type SessionDetail,
  type SessionSummary,
  type SetType,
  send,
  toLocalInput,
  volume,
  WEIGHT_UNITS,
  type WeightUnit,
  type WgerResult,
  type WSet,
} from "./api";
import { PlateDialog, RestTimer } from "./GymTools";
import { type Profile, shown, stored, useProfile } from "./meer";
import { dropDraft, editing, isOffline, keepDraft, readDraft, type SessionForm, sessionBody } from "./offline";
import { ExercisePicker } from "./Picker";
import { type Column, COLUMNS, columnsOf, planText, setText, unitName, unitOf, weightHeading } from "./sets";

const SAVE_MS = 1500;

export function SessionRow({ s, byId }: { s: SessionSummary; byId: Map<string, Exercise> }): JSX.Element {
  const names = s.exercise_ids.slice(0, 4).map((id) => exerciseName(byId.get(id)));
  const more = s.exercise_ids.length - names.length;
  const title = s.name || s.routine_name || t("workouts.session.untitled");
  return (
    <li className="wo-row">
      <Link to={`/sport/workouts/training/${s.id}`} className="wo-row-title">
        {s.day ? `${title} · ${s.day}` : title}
      </Link>
      <span className="muted">
        {fmt.dateTime(s.started_at)} · {t("workouts.sets.count", { n: s.sets })}
        {s.volume > 0 && ` · ${t("workouts.units.kg", { v: fmt.number(Math.round(s.volume)) })}`}
        {s.impression ? ` · ${t(`workouts.impression.${IMPRESSION[s.impression as 1 | 2 | 3]}`)}` : ""}
      </span>
      {names.length > 0 && (
        <span className="wo-row-sub">
          {names.join(", ")}
          {more > 0 && ` ${t("workouts.andMore", { n: more })}`}
        </span>
      )}
    </li>
  );
}

export function StartDialog({ onClose }: { onClose(): void }): JSX.Element {
  const [routines, setRoutines] = useState<Routine[] | null>(null);
  const [routine, setRoutine] = useState("");
  const [day, setDay] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    get<Routine[]>("/routines").then((r) => setRoutines(r.filter((x) => !x.archived)), fail);
  }, []);
  const current = routines?.find((r) => r.id === routine);

  async function start(e: FormEvent): Promise<void> {
    e.preventDefault();
    setBusy(true);
    try {
      const s = await send<{ id: string }>("POST", "/sessions", routine ? { routine_id: routine, day } : {});
      onClose();
      navigate(`/sport/workouts/training/${s.id}`);
    } catch (err) {
      fail(err);
      setBusy(false);
    }
  }

  return (
    <Dialog title={t("workouts.start.title")} onClose={onClose} size="s">
      {!routines ? (
        <Spinner />
      ) : (
        <form className="wo-form" onSubmit={(e) => void start(e)}>
          <Field label={t("workouts.start.routine")}>
            {(c) => (
              <select
                {...c}
                data-autofocus
                value={routine}
                onChange={(e) => {
                  setRoutine(e.target.value);
                  setDay(routines.find((r) => r.id === e.target.value)?.days[0] ?? "");
                }}
              >
                <option value="">{t("workouts.start.empty")}</option>
                {routines.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name}
                  </option>
                ))}
              </select>
            )}
          </Field>
          {current && current.days.length > 1 && (
            <Field label={t("workouts.start.day")}>
              {(c) => (
                <select {...c} value={day} onChange={(e) => setDay(e.target.value)}>
                  {current.days.map((d) => (
                    <option key={d} value={d}>
                      {d || t("workouts.routine.noDay")}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          )}
          <div className="wo-actions">
            <Button onClick={onClose}>{t("workouts.cancel")}</Button>
            <Button type="submit" variant="primary" busy={busy}>
              {t("workouts.start.go")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

const WGER_ROWS = ["routines", "templates", "sessions", "sets", "weights", "measures", "photos"] as const;

export function WgerDialog({ onClose, onDone }: { onClose(): void; onDone(): void }): JSX.Element {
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

  /** What is here of one kind after the import: everything from wger, not only what is new. */
  function here(r: WgerResult, k: (typeof WGER_ROWS)[number]): number {
    if (k === "sessions" || k === "sets") return r.here?.[k] ?? r[k];
    return r[k] ?? 0;
  }

  return (
    <Dialog title={t("workouts.wger.title")} onClose={onClose} size="m">
      {result ? (
        <div className="wo-form">
          <p role="status">{t("workouts.wger.done")}</p>
          <table className="wo-compare">
            <thead>
              <tr>
                <th scope="col">{t("workouts.wger.what")}</th>
                <th scope="col">{t("workouts.wger.inWger")}</th>
                <th scope="col">{t("workouts.wger.here")}</th>
              </tr>
            </thead>
            <tbody>
              {WGER_ROWS.filter((k) => k !== "templates" || result.templates > 0 || (result.source?.templates ?? 0) > 0).map((k) => (
                <tr key={k}>
                  <th scope="row">{t(`workouts.wger.kind.${k}`)}</th>
                  <td>{result.source?.[k] ?? "–"}</td>
                  <td>{here(result, k)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted">{t("workouts.wger.compareHint")}</p>
          <ul className="wo-notes muted">
            <li>{t("workouts.wger.fresh", { sessions: t("workouts.wger.sessions", { n: result.sessions }), sets: t("workouts.wger.sets", { n: result.sets }) })}</li>
            <li>{t("workouts.wger.exercises", { n: result.exercises })}</li>
            {result.refreshed > 0 && <li>{t("workouts.wger.refreshed", { n: result.refreshed })}</li>}
            {result.merged > 0 && <li>{t("workouts.wger.merged", { n: result.merged })}</li>}
            {result.progressions > 0 && <li>{t("workouts.wger.progressions", { n: result.progressions })}</li>}
            {result.rules_skipped > 0 && <li>{t("workouts.wger.rulesSkipped", { n: result.rules_skipped })}</li>}
            {result.profile?.length > 0 && (
              <li>
                {t("workouts.wger.profile", {
                  fields: result.profile.map((f) => t(`workouts.wger.profileFields.${f as "height"}`)).join(", "),
                })}
              </li>
            )}
            {result.no_routines && <li>{t("workouts.wger.noRoutines")}</li>}
            {result.skipped > 0 && <li>{t("workouts.wger.skipped", { n: result.skipped })}</li>}
          </ul>
          <div className="wo-actions">
            <Button variant="primary" onClick={onClose}>
              {t("workouts.close")}
            </Button>
          </div>
        </div>
      ) : (
        <form className="wo-form" onSubmit={(e) => void run(e)}>
          <p className="muted">{t("workouts.wger.intro")}</p>
          <Field label={t("workouts.wger.url")} hint={t("workouts.wger.urlHint")}>
            {(c) => <input {...c} type="url" required data-autofocus value={url} onChange={(e) => setUrl(e.target.value)} placeholder={t("workouts.wger.urlPlaceholder")} />}
          </Field>
          <Field label={t("workouts.wger.key")} hint={t("workouts.wger.keyHint")} error={error}>
            {(c) => <input {...c} type="password" required autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} />}
          </Field>
          <label className="wo-check">
            <input type="checkbox" checked={refresh} onChange={(e) => setRefresh(e.target.checked)} />
            {t("workouts.wger.refresh")}
          </label>
          <p className="muted">{t("workouts.wger.refreshHint")}</p>
          <div className="wo-actions">
            <Button onClick={onClose}>{t("workouts.cancel")}</Button>
            <Button type="submit" variant="primary" busy={busy}>
              {t("workouts.wger.go")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

function num(v: string): number | null {
  if (v.trim() === "") return null;
  const n = Number(v.replace(",", "."));
  return Number.isFinite(n) && n >= 0 ? n : null;
}

/** Een gewicht in kg (zoals bewaard) als tekst in de eenheid van het profiel. */
export function weightText(kg: number, unit: Profile["unit"]): string {
  return t(unit === "lb" ? "workouts.units.lb" : "workouts.units.kg", { v: fmt.number(Math.round((shown(kg, unit) ?? 0) * 10) / 10) });
}

function formOf(d: SessionDetail): SessionForm {
  return {
    name: d.name,
    day: d.day,
    started: toLocalInput(d.started_at),
    ended: d.ended_at ? toLocalInput(d.ended_at) : "",
    notes: d.notes,
    impression: d.impression,
    sets: d.sets,
  };
}

/** Every 20 s another try while the connection is away (and at once when the browser says it
 * is back). */
const RETRY_MS = 20_000;

export function SessionEditor({
  id,
  exercises,
  byId,
  onExercisesChanged,
}: {
  id: string;
  exercises: readonly Exercise[];
  byId: Map<string, Exercise>;
  onExercisesChanged(): void;
}): JSX.Element {
  const uid = useCurrentUser()?.id ?? "";
  const [detail, setDetail] = useState<SessionDetail | null>(null);
  const [form, setForm] = useState<SessionForm | null>(null);
  const [state, setState] = useState<"saved" | "dirty" | "saving" | "offline">("saved");
  const [picking, setPicking] = useState(false);
  const profile = useProfile();
  const [rest, setRest] = useState<{ until: number; total: number } | null>(null);
  const [plates, setPlates] = useState<{ weight: number | null } | null>(null);
  const [gym, setGym] = useState(false);
  const [focus, setFocus] = useState(0);
  // The columns the user added to an exercise (extra weight, a time, ...), by exercise
  const [extra, setExtra] = useState<Record<string, Column[]>>({});
  const stopRest = useCallback(() => setRest(null), []);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const latest = useRef<SessionForm | null>(null);
  const loaded = useRef<SessionDetail | null>(null);

  async function save(f: SessionForm): Promise<SessionDetail | null> {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    const d = loaded.current;
    if (!d) return null;
    setState("saving");
    try {
      const out = await send<SessionDetail>("PUT", `/sessions/${id}`, sessionBody(f, d));
      if (latest.current === f || latest.current === null) {
        // The server has it: nothing left to keep on this device
        if (uid) dropDraft(uid, id);
        setState("saved");
      } else setState("dirty");
      return out;
    } catch (e) {
      if (isOffline(e)) setState("offline");
      else {
        fail(e);
        setState("dirty");
      }
      return null;
    }
  }

  useEffect(() => {
    editing(id);
    const draft = uid ? readDraft(uid, id) : null;
    const open = (d: SessionDetail, f: SessionForm): void => {
      loaded.current = d;
      setDetail(d);
      setForm(f);
    };
    get<SessionDetail>(`/sessions/${id}`).then(
      (d) => {
        open(d, draft?.form ?? formOf(d));
        if (draft) {
          // What this device still held for this training goes to the server now
          latest.current = draft.form;
          void save(draft.form);
        }
      },
      (e) => {
        if (draft && isOffline(e)) {
          open(draft.detail, draft.form);
          latest.current = draft.form;
          setState("offline");
        } else fail(e);
      },
    );
    return () => editing(null);
    // biome-ignore lint/correctness/useExhaustiveDependencies: save only uses refs, the id and the user
  }, [id, uid]);

  // Bij weggaan wat nog niet opgeslagen is toch bewaren
  useEffect(
    () => () => {
      if (timer.current && latest.current) {
        clearTimeout(timer.current);
        void save(latest.current);
      }
    },
    // biome-ignore lint/correctness/useExhaustiveDependencies: alleen bij weggaan
    [],
  );

  // Without a connection: try again when the browser says it is back, and every now and then
  useEffect(() => {
    if (state !== "offline") return;
    const again = (): void => {
      if (latest.current) void save(latest.current);
    };
    window.addEventListener("online", again);
    const every = window.setInterval(again, RETRY_MS);
    return () => {
      window.removeEventListener("online", again);
      window.clearInterval(every);
    };
    // biome-ignore lint/correctness/useExhaustiveDependencies: save only uses refs, the id and the user
  }, [state]);

  function change(patch: Partial<SessionForm> | ((cur: SessionForm) => Partial<SessionForm>)): void {
    setForm((cur) => {
      if (!cur) return cur;
      const next = { ...cur, ...(typeof patch === "function" ? patch(cur) : patch) };
      latest.current = next;
      // Kept on this device until the server has it, so nothing is lost without a connection
      if (uid && loaded.current) keepDraft(uid, id, { form: next, detail: loaded.current });
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => void save(next), SAVE_MS);
      return next;
    });
    setState("dirty");
  }

  function setSet(index: number, patch: Partial<WSet>): void {
    if (!form) return;
    change({ sets: form.sets.map((s, i) => (i === index ? { ...s, ...patch } : s)) });
  }

  function plansOf(exerciseId: string): PlanLine[] {
    return detail?.plan?.filter((p) => p.exercise_id === exerciseId) ?? [];
  }

  /** The line of the plan for a set: that of its kind (warm-up, ...), else the first one. */
  function planOf(exerciseId: string, type: SetType | undefined = ""): PlanLine | undefined {
    const lines = plansOf(exerciseId);
    return lines.find((p) => (p.set_type ?? "") === (type ?? "")) ?? lines[0];
  }

  /** Een set afvinken: de rust start, en in de gym-modus gaat het naar de volgende oefening
   * (bij een superset om de beurt). */
  function markDone(index: number, done: boolean): void {
    if (!form) return;
    const set = form.sets[index];
    if (!set) return;
    const secs = planOf(set.exercise_id, set.set_type)?.rest_s ?? profile.rest_s;
    setSet(index, done ? { done, rest_s: secs } : { done });
    if (!done) return;
    if (secs > 0) setRest({ until: Date.now() + secs * 1000, total: secs });
    if (!gym) return;
    const after = form.sets.map((s, i) => (i === index ? { ...s, done } : s));
    const groups = groupSets(after);
    const at = groups.findIndex((g) => g.exercise_id === set.exercise_id);
    const open = (g: (typeof groups)[number]) => g.rows.some((r) => !r.set.done);
    const letter = planOf(set.exercise_id)?.superset;
    for (let k = 1; k <= groups.length; k++) {
      const g = groups[(at + k) % groups.length];
      if (g && letter && planOf(g.exercise_id)?.superset === letter && open(g)) {
        setFocus((at + k) % groups.length);
        return;
      }
    }
    const cur = groups[at];
    if (cur && open(cur)) return;
    const next = groups.findIndex((g, i) => i > at && open(g));
    const any = next >= 0 ? next : groups.findIndex(open);
    if (any >= 0) setFocus(any);
  }

  function addSet(exerciseId: string): void {
    if (!form) return;
    const mine = form.sets.filter((s) => s.exercise_id === exerciseId);
    const last = mine[mine.length - 1];
    const fresh: WSet = {
      exercise_id: exerciseId,
      reps: last?.reps ?? null,
      weight: last?.weight ?? null,
      seconds: last?.seconds ?? null,
      distance: last?.distance ?? null,
      rir: null,
      done: false,
      note: "",
      set_type: last?.set_type ?? "",
      weight_unit: last?.weight_unit ?? "",
    };
    const at = form.sets.lastIndexOf(last as WSet);
    const sets = [...form.sets];
    sets.splice(at < 0 ? sets.length : at + 1, 0, fresh);
    change({ sets });
  }

  /** Another unit for the weights of one exercise. The number on the screen stays what it was
   * (4 stays 4, whether it meant kg, lb or plates). */
  function setUnit(exerciseId: string, next: WeightUnit): void {
    change((cur) => ({
      sets: cur.sets.map((s) => {
        const was = s.weight_unit ?? "";
        if (s.exercise_id !== exerciseId || was === next) return s;
        let weight = s.weight;
        if (weight !== null && profile.unit === "lb" && (was === "") !== (next === "")) weight = next === "" ? stored(weight, "lb") : shown(weight, "lb");
        return { ...s, weight_unit: next, weight };
      }),
    }));
  }

  async function addExercise(e: Exercise): Promise<void> {
    setPicking(false);
    if (!form) return;
    let prev = detail?.previous[e.id];
    if (!prev && detail) {
      // Wat je de vorige keer deed, ook voor een oefening die er nog niet in stond
      try {
        prev = await get<WSet[]>(`/exercises/${e.id}/last?before=${encodeURIComponent(detail.started_at)}`);
        const found = prev;
        setDetail((d) => (d ? { ...d, previous: { ...d.previous, [e.id]: found } } : d));
      } catch {
        prev = undefined;
      }
    }
    const base = prev?.length ? prev : [null, null, null];
    const sets = base.map(
      (p): WSet => ({
        exercise_id: e.id,
        reps: p?.reps ?? null,
        weight: p?.weight ?? null,
        seconds: p?.seconds ?? null,
        distance: p?.distance ?? null,
        rir: null,
        done: false,
        note: "",
        set_type: p?.set_type ?? "",
        weight_unit: p?.weight_unit ?? "",
      }),
    );
    change((cur) => ({ sets: [...cur.sets, ...sets] }));
  }

  async function finish(): Promise<void> {
    if (!form) return;
    const f = { ...form, ended: form.ended || toLocalInput(new Date().toISOString()) };
    latest.current = f;
    setForm(f);
    if (uid && loaded.current) keepDraft(uid, id, { form: f, detail: loaded.current });
    const out = await save(f);
    if (!out) return;
    for (const r of out.records ?? []) toast(recordText(r, byId, profile.unit));
    navigate("/sport/workouts");
  }

  async function remove(): Promise<void> {
    const ok = await confirm({ title: t("workouts.session.deleteTitle"), confirm: t("workouts.delete"), danger: true });
    if (!ok) return;
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    latest.current = null;
    try {
      await send("DELETE", `/sessions/${id}`);
      if (uid) dropDraft(uid, id);
      navigate("/sport/workouts/trainingen");
    } catch (e) {
      fail(e);
    }
  }

  if (!form || !detail) return <Spinner />;
  const groups = groupSets(form.sets);
  const shownGroups = gym ? groups.filter((_, i) => i === Math.min(focus, groups.length - 1)) : groups;
  const dayType = (DAY_TYPES as readonly string[]).includes(detail.day_type ?? "") ? ((detail.day_type ?? "") as DayType) : "";
  return (
    <div className="wo-stack">
      {state === "offline" && (
        <p className="wo-offline" role="status">
          {t("workouts.offline.banner")}
        </p>
      )}
      <section className="wo-card wo-session-head">
        <div className="wo-grid">
          <Field label={t("workouts.session.name")}>
            {(c) => (
              <input {...c} value={form.name} placeholder={detail.routine_name ?? ""} onChange={(e) => change({ name: e.target.value })} />
            )}
          </Field>
          <Field label={t("workouts.session.start")}>
            {(c) => <input {...c} type="datetime-local" value={form.started} onChange={(e) => change({ started: e.target.value })} />}
          </Field>
          <Field label={t("workouts.session.end")}>
            {(c) => <input {...c} type="datetime-local" value={form.ended} onChange={(e) => change({ ended: e.target.value })} />}
          </Field>
          <Field label={t("workouts.session.impression")}>
            {(c) => (
              <select {...c} value={form.impression ?? ""} onChange={(e) => change({ impression: e.target.value ? Number(e.target.value) : null })}>
                <option value="">–</option>
                <option value="1">{t("workouts.impression.hard")}</option>
                <option value="2">{t("workouts.impression.normal")}</option>
                <option value="3">{t("workouts.impression.good")}</option>
              </select>
            )}
          </Field>
        </div>
        <p className="muted" role="status">
          {detail.routine_name && `${detail.routine_name}${form.day ? ` · ${form.day}` : ""} · `}
          {weightText(Math.round(volume(form.sets)), profile.unit)} ·{" "}
          {state === "saved" ? t("workouts.saved") : state === "saving" ? t("workouts.saving") : state === "offline" ? t("workouts.offline.waiting") : t("workouts.unsaved")}
        </p>
        {dayType && (
          <p className="muted">
            <span className="wo-chip wo-chip-first">{t(`workouts.dayTypes.${dayType}`)}</span> {t(`workouts.dayTypeHints.${dayType}`)}
          </p>
        )}
        <div className="wo-actions wo-actions-start">
          <Button variant={gym ? "primary" : undefined} aria-pressed={gym} onClick={() => setGym(!gym)}>
            {t("workouts.gym.mode")}
          </Button>
          <Button onClick={() => setPlates({ weight: null })}>{t("workouts.gym.plates")}</Button>
        </div>
      </section>

      {gym && groups.length > 1 && (
        <nav className="wo-gym-nav" aria-label={t("workouts.gym.mode")}>
          <Button disabled={focus <= 0} onClick={() => setFocus(Math.max(0, focus - 1))}>
            {t("workouts.gym.prev")}
          </Button>
          <span>{t("workouts.gym.of", { n: Math.min(focus, groups.length - 1) + 1, total: groups.length })}</span>
          <Button disabled={focus >= groups.length - 1} onClick={() => setFocus(Math.min(groups.length - 1, focus + 1))}>
            {t("workouts.gym.next")}
          </Button>
        </nav>
      )}

      {shownGroups.map((g) => {
        const ex = byId.get(g.exercise_id);
        const name = exerciseName(ex);
        const sets = g.rows.map((r) => r.set);
        const cols = columnsOf(ex?.kind ?? "weight", sets, extra[g.exercise_id]);
        const unit = unitOf(sets);
        const prev = detail.previous[g.exercise_id];
        const plans = plansOf(g.exercise_id);
        const plan = plans[0];
        const missing = COLUMNS.filter((c) => !cols[c]);
        return (
          <section key={g.exercise_id} className={`wo-card wo-exercise${gym ? " wo-gym" : ""}`}>
            <h2>
              <Link to={`/sport/workouts/oefening/${g.exercise_id}`}>{name}</Link>
              {plan?.superset && <span className="wo-chip">{t("workouts.routine.supersetN", { s: plan.superset })}</span>}
            </h2>
            {plan && (
              <p className="muted">
                {t("workouts.session.plannedText", { plan: planText(plans) })}
                {plan.rir !== null && ` · ${t("workouts.session.plannedRir", { rir: fmt.number(plan.rir) })}`}
                {plan.note && ` · ${plan.note}`}
              </p>
            )}
            {prev?.length ? <p className="muted wo-prev">{t("workouts.session.previous", { sets: prev.map((p) => setText(p, profile.unit)).join(", ") })}</p> : null}
            <div className="wo-scroll">
              <table className="wo-sets">
                <thead>
                  <tr>
                    <th scope="col">{t("workouts.sets.set")}</th>
                    {cols.weight && <th scope="col">{weightHeading(unit, profile.unit)}</th>}
                    {cols.reps && <th scope="col">{t("workouts.sets.reps")}</th>}
                    {cols.seconds && <th scope="col">{t("workouts.sets.seconds")}</th>}
                    {cols.distance && <th scope="col">{t("workouts.sets.distance")}</th>}
                    <th scope="col">{t("workouts.sets.rir")}</th>
                    <th scope="col">{t("workouts.sets.done")}</th>
                    <th scope="col">
                      <span className="sr-only">{t("workouts.delete")}</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {g.rows.map(({ set, index }, n) => (
                    <tr key={index} className={set.done ? "wo-done" : undefined}>
                      <td>
                        <span className="wo-setno" title={t(`workouts.setTypes.${set.set_type || "normal"}`)}>
                          <span aria-hidden="true">
                            {n + 1}
                            {set.set_type ? <span className="wo-settag">{t(`workouts.setTypeShort.${set.set_type}`)}</span> : null}
                          </span>
                          <select
                            aria-label={t("workouts.sets.typeOf", { n: n + 1 })}
                            value={set.set_type ?? ""}
                            onChange={(e) => setSet(index, { set_type: e.target.value as SetType })}
                          >
                            {SET_TYPES.map((x) => (
                              <option key={x} value={x}>
                                {t(`workouts.setTypes.${x || "normal"}`)}
                              </option>
                            ))}
                          </select>
                        </span>
                      </td>
                      {cols.weight && (
                        <td>
                          <WeightInput
                            label={t("workouts.sets.weightOf", { n: n + 1 })}
                            value={set.weight}
                            plain={Boolean(set.weight_unit)}
                            unit={profile.unit}
                            onChange={(w) => setSet(index, { weight: w })}
                          />
                          {(set.weight_unit ?? "") !== unit && <span className="muted"> {unitName(set.weight_unit, profile.unit)}</span>}
                        </td>
                      )}
                      {cols.reps && (
                        <td>
                          <input
                            inputMode="numeric"
                            aria-label={t("workouts.sets.repsOf", { n: n + 1 })}
                            value={set.reps ?? ""}
                            onChange={(e) => {
                              const v = num(e.target.value);
                              setSet(index, { reps: v === null ? null : Math.round(v) });
                            }}
                          />
                        </td>
                      )}
                      {cols.seconds && (
                        <td>
                          <input
                            inputMode="numeric"
                            aria-label={t("workouts.sets.secondsOf", { n: n + 1 })}
                            value={set.seconds ?? ""}
                            onChange={(e) => {
                              const v = num(e.target.value);
                              setSet(index, { seconds: v === null ? null : Math.round(v) });
                            }}
                          />
                        </td>
                      )}
                      {cols.distance && (
                        <td>
                          <input
                            inputMode="decimal"
                            aria-label={t("workouts.sets.distanceOf", { n: n + 1 })}
                            value={set.distance ?? ""}
                            onChange={(e) => setSet(index, { distance: num(e.target.value) })}
                          />
                        </td>
                      )}
                      <td>
                        <input
                          inputMode="decimal"
                          className="wo-narrow"
                          aria-label={t("workouts.sets.rirOf", { n: n + 1 })}
                          value={set.rir ?? ""}
                          onChange={(e) => setSet(index, { rir: num(e.target.value) })}
                        />
                      </td>
                      <td>
                        <input
                          type="checkbox"
                          aria-label={t("workouts.sets.doneOf", { n: n + 1 })}
                          checked={set.done}
                          onChange={(e) => markDone(index, e.target.checked)}
                        />
                      </td>
                      <td className="wo-row-buttons">
                        {cols.weight && !set.weight_unit && (
                          <IconButton
                            icon="toolbox"
                            label={t("workouts.gym.platesOf", { n: n + 1 })}
                            onClick={() => setPlates({ weight: shown(set.weight, profile.unit) })}
                          />
                        )}
                        <IconButton
                          icon="trash"
                          label={t("workouts.sets.remove", { n: n + 1 })}
                          onClick={() => change({ sets: form.sets.filter((_, i) => i !== index) })}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="wo-set-tools">
              <Button variant="link" onClick={() => addSet(g.exercise_id)}>
                {t("workouts.sets.add")}
              </Button>
              {missing.length > 0 && (
                <select
                  aria-label={t("workouts.sets.addFieldOf", { name })}
                  value=""
                  onChange={(e) => {
                    const c = e.target.value as Column | "";
                    if (c) setExtra({ ...extra, [g.exercise_id]: [...(extra[g.exercise_id] ?? []), c] });
                  }}
                >
                  <option value="">{t("workouts.sets.addField")}</option>
                  {missing.map((c) => (
                    <option key={c} value={c}>
                      {t(`workouts.sets.fields.${c}`)}
                    </option>
                  ))}
                </select>
              )}
              {cols.weight && (
                <select aria-label={t("workouts.sets.unitOf", { name })} value={unit} onChange={(e) => setUnit(g.exercise_id, e.target.value as WeightUnit)}>
                  {WEIGHT_UNITS.map((u) => (
                    <option key={u} value={u}>
                      {unitName(u, profile.unit)}
                    </option>
                  ))}
                </select>
              )}
            </div>
          </section>
        );
      })}
      {groups.length === 0 && <p className="muted">{t("workouts.session.noSets")}</p>}

      <div className="wo-actions wo-actions-start">
        <Button onClick={() => setPicking(true)}>{t("workouts.session.addExercise")}</Button>
      </div>
      <section className="wo-card">
        <Field label={t("workouts.session.notes")}>
          {(c) => <textarea {...c} rows={3} value={form.notes} onChange={(e) => change({ notes: e.target.value })} />}
        </Field>
      </section>
      <div className="wo-actions">
        <Button variant="danger" onClick={() => void remove()}>
          {t("workouts.delete")}
        </Button>
        <Button busy={state === "saving"} onClick={() => void save(form)}>
          {t("workouts.save")}
        </Button>
        <Button variant="primary" onClick={() => void finish()}>
          {t("workouts.session.finish")}
        </Button>
      </div>
      {rest && <RestTimer until={rest.until} total={rest.total} sound={profile.sound} onChange={(until) => setRest({ ...rest, until })} onDone={stopRest} />}
      {plates && <PlateDialog weight={plates.weight} profile={profile} onClose={() => setPlates(null)} />}
      {picking && (
        <ExercisePicker
          exercises={exercises}
          onPick={(e) => void addExercise(e)}
          onCreated={onExercisesChanged}
          onClose={() => setPicking(false)}
        />
      )}
    </div>
  );
}

/** Een gewicht typen in de eenheid van het profiel; bewaard in kg. Wat je typt blijft staan
 * (ook "82," of een lb-waarde die in kg niet rond is). `plain`: the number is no mass (plates,
 * a speed) and is kept as typed. */
export function WeightInput({
  label,
  value,
  plain,
  unit,
  className,
  onChange,
}: {
  label: string;
  value: number | null;
  plain: boolean;
  unit: Profile["unit"];
  className?: string;
  onChange(value: number | null): void;
}): JSX.Element {
  const [text, setText] = useState(() => weightInputText(value, plain, unit));
  const last = useRef({ value, plain });
  useEffect(() => {
    if (value !== last.current.value || plain !== last.current.plain) {
      last.current = { value, plain };
      setText(weightInputText(value, plain, unit));
    }
  }, [value, plain, unit]);
  return (
    <input
      inputMode="decimal"
      className={className}
      aria-label={label}
      value={text}
      onChange={(e) => {
        setText(e.target.value);
        const typed = num(e.target.value);
        const v = plain ? typed : stored(typed, unit);
        last.current = { value: v, plain };
        onChange(v);
      }}
    />
  );
}

function weightInputText(value: number | null, plain: boolean, unit: Profile["unit"]): string {
  return value === null ? "" : String(plain ? value : shown(value, unit));
}

function recordText(r: NewRecord, byId: Map<string, Exercise>, unit: Profile["unit"]): string {
  const name = exerciseName(byId.get(r.exercise_id));
  const v = r.kind === "max_reps" ? fmt.number(r.value) : weightText(r.value, unit);
  return t(`workouts.records.new.${r.kind}`, { name, v });
}
