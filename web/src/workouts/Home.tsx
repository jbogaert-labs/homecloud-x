// The start screen of Workouts: blocks the user picks and orders (home.ts keeps the list in the
// profile). Numbers, the goal of the week, sessions per week, start a day of a routine, the
// last sessions, body weight and the last measurements.

import { type JSX, useEffect, useState } from "react";
import { fmt, locale, t } from "../i18n";
import { Link } from "../links";
import { navigate } from "../router";
import { Button, IconButton } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Spinner } from "../ui/Spinner";
import { type Exercise, fail, get, type Overview, type Routine, type SessionSummary, send, type Weight } from "./api";
import { BarChart, LineChart } from "./charts";
import { type HomeBlock, homeBlocks, homeChoices, moved } from "./home";
import { type MeasureCat, patchProfile, type Profile, shown, useProfile } from "./meer";
import { SessionRow, weightText } from "./Session";
import { DAY_MS, moment } from "./trend";

/** The weight block shows the last three months. */
const WEIGHT_DAYS = 90;

export function OverviewView({ byId }: { byId: Map<string, Exercise> }): JSX.Element {
  const profile = useProfile();
  const blocks = homeBlocks(profile.home);
  const [ov, setOv] = useState<Overview | null>(null);
  const [recent, setRecent] = useState<SessionSummary[] | null>(null);
  const [routines, setRoutines] = useState<Routine[] | null>(null);
  const [weights, setWeights] = useState<Weight[] | null>(null);
  const [measures, setMeasures] = useState<MeasureCat[] | null>(null);
  const [edit, setEdit] = useState(false);
  const wantWeight = blocks.includes("weight");
  const wantMeasures = blocks.includes("measures");
  useEffect(() => {
    get<Overview>("/overview").then(setOv, fail);
    get<{ items: SessionSummary[] }>("/sessions?limit=5").then((r) => setRecent(r.items), () => setRecent([]));
    get<Routine[]>("/routines").then(setRoutines, () => setRoutines([]));
  }, []);
  // Only asked for when the block is on
  useEffect(() => {
    if (wantWeight) get<Weight[]>("/weight").then(setWeights, () => setWeights([]));
  }, [wantWeight]);
  useEffect(() => {
    if (wantMeasures) get<MeasureCat[]>("/measures").then(setMeasures, () => setMeasures([]));
  }, [wantMeasures]);
  if (!ov || !recent || !routines) return <Spinner />;
  const weekLabel = (w: string) =>
    new Intl.DateTimeFormat(locale(), { day: "numeric", month: "numeric" }).format(new Date(`${w}T12:00:00`));

  async function startFrom(routine: Routine, day: string): Promise<void> {
    try {
      const s = await send<{ id: string }>("POST", "/sessions", { routine_id: routine.id, day });
      navigate(`/sport/workouts/training/${s.id}`);
    } catch (e) {
      fail(e);
    }
  }

  const active = routines.filter((r) => !r.archived);
  const block = (b: HomeBlock): JSX.Element | null => {
    switch (b) {
      case "numbers":
        return (
          <dl key={b} className="wo-stats">
            <div>
              <dt>{t("workouts.overview.thisWeek")}</dt>
              <dd>{ov.this_week}</dd>
            </div>
            <div>
              <dt>{t("workouts.overview.total")}</dt>
              <dd>{ov.total_sessions}</dd>
            </div>
            <div>
              <dt>{t("workouts.overview.routines")}</dt>
              <dd>{ov.routines}</dd>
            </div>
            <div>
              <dt>{t("workouts.overview.weight")}</dt>
              <dd>{ov.last_weight ? weightText(ov.last_weight.weight, profile.unit) : "–"}</dd>
            </div>
          </dl>
        );
      case "goal": {
        const goal = profile.goal_per_week;
        return (
          <section key={b} className="wo-card">
            <h2>{t("workouts.home.blocks.goal")}</h2>
            {goal > 0 ? (
              <>
                <p>{t("workouts.home.goalOf", { n: ov.this_week, goal })}</p>
                <span className="wo-hbar" aria-hidden="true">
                  <span style={{ width: `${Math.min(100, (ov.this_week / goal) * 100)}%` }} />
                </span>
              </>
            ) : (
              <p className="muted">{t("workouts.home.noGoal")}</p>
            )}
          </section>
        );
      }
      case "weeks":
        return (
          <BarChart
            key={b}
            title={t("workouts.overview.perWeek")}
            rows={ov.weeks.map((w) => ({
              key: w.week,
              label: weekLabel(w.week),
              value: w.sessions,
              text: `${t("workouts.sessions.count", { n: w.sessions })} · ${weightText(Math.round(w.volume), profile.unit)}`,
            }))}
          />
        );
      case "start":
        if (active.length === 0) return null;
        return (
          <section key={b} className="wo-card">
            <h2>{t("workouts.overview.startFrom")}</h2>
            <ul className="wo-quick">
              {active.flatMap((r) =>
                (r.days.length ? r.days : [""]).map((d) => (
                  <li key={`${r.id}-${d}`}>
                    <Button onClick={() => void startFrom(r, d)}>{d ? `${r.name} · ${d}` : r.name}</Button>
                  </li>
                )),
              )}
            </ul>
          </section>
        );
      case "recent":
        return (
          <section key={b} className="wo-card">
            <h2>{t("workouts.overview.recent")}</h2>
            {recent.length === 0 ? (
              <p className="muted">{t("workouts.sessions.empty")}</p>
            ) : (
              <ul className="wo-list">
                {recent.map((s) => (
                  <SessionRow key={s.id} s={s} byId={byId} />
                ))}
              </ul>
            )}
            <Link to="/sport/workouts/trainingen">{t("workouts.overview.allSessions")}</Link>
          </section>
        );
      case "weight":
        return <WeightBlock key={b} rows={weights} unit={profile.unit} />;
      case "measures":
        return <MeasuresBlock key={b} cats={measures} />;
    }
  };

  return (
    <div className="wo-stack">
      {blocks.map(block)}
      <div className="wo-actions wo-actions-start">
        <Button variant="link" onClick={() => setEdit(true)}>
          {t("workouts.home.edit")}
        </Button>
      </div>
      {edit && <HomeDialog profile={profile} onClose={() => setEdit(false)} />}
    </div>
  );
}

function WeightBlock({ rows, unit }: { rows: Weight[] | null; unit: Profile["unit"] }): JSX.Element {
  if (!rows) return <Spinner />;
  const from = Date.now() - WEIGHT_DAYS * DAY_MS;
  const points = rows
    .map((w) => ({ x: moment(w.day, w.time), y: shown(w.weight, unit) ?? 0, label: fmt.date(`${w.day}T12:00:00`), text: weightText(w.weight, unit) }))
    .filter((p) => p.x >= from);
  if (points.length === 0) {
    return (
      <section className="wo-card">
        <h2>{t("workouts.weight.chart")}</h2>
        <p className="muted">{t("workouts.home.noWeight")}</p>
        <Link to="/sport/workouts/gewicht">{t("workouts.home.toWeight")}</Link>
      </section>
    );
  }
  return (
    <>
      <LineChart title={t("workouts.weight.chart")} points={points} />
      <Link to="/sport/workouts/gewicht">{t("workouts.home.toWeight")}</Link>
    </>
  );
}

function MeasuresBlock({ cats }: { cats: MeasureCat[] | null }): JSX.Element {
  if (!cats) return <Spinner />;
  const withValue = cats.filter((c) => c.values.length > 0);
  return (
    <section className="wo-card">
      <h2>{t("workouts.home.blocks.measures")}</h2>
      {withValue.length === 0 ? (
        <p className="muted">{t("workouts.home.noMeasures")}</p>
      ) : (
        <ul className="wo-list">
          {withValue.map((c) => {
            const last = c.values[c.values.length - 1];
            if (!last) return null;
            return (
              <li key={c.id} className="wo-row wo-row-inline">
                <span className="wo-row-title">{c.name}</span>
                <span className="muted">
                  {fmt.number(last.value)} {c.unit} · {fmt.date(`${last.day}T12:00:00`)}
                </span>
              </li>
            );
          })}
        </ul>
      )}
      <Link to="/sport/workouts/lichaam/maten">{t("workouts.home.toMeasures")}</Link>
    </section>
  );
}

/** Pick the blocks of the start screen and their order. */
function HomeDialog({ profile, onClose }: { profile: Profile; onClose(): void }): JSX.Element {
  const [list, setList] = useState(() => homeChoices(profile.home));
  const [busy, setBusy] = useState(false);
  const none = !list.some((c) => c.on);

  async function save(): Promise<void> {
    setBusy(true);
    try {
      await patchProfile({ home: list.filter((c) => c.on).map((c) => c.id) });
      onClose();
    } catch (e) {
      fail(e);
      setBusy(false);
    }
  }

  return (
    <Dialog title={t("workouts.home.title")} onClose={onClose} size="s">
      <div className="wo-form">
        <p className="muted">{t("workouts.home.hint")}</p>
        <ul className="wo-list">
          {list.map((c, i) => {
            const name = t(`workouts.home.blocks.${c.id}`);
            return (
              <li key={c.id} className="wo-row wo-row-inline">
                <label className="wo-check wo-grow">
                  <input type="checkbox" checked={c.on} onChange={(e) => setList(list.map((x) => (x.id === c.id ? { ...x, on: e.target.checked } : x)))} />
                  {name}
                </label>
                <IconButton icon="chevron-up" label={t("workouts.home.up", { name })} disabled={i === 0} onClick={() => setList(moved(list, i, -1))} />
                <IconButton icon="chevron-down" label={t("workouts.home.down", { name })} disabled={i === list.length - 1} onClick={() => setList(moved(list, i, 1))} />
              </li>
            );
          })}
        </ul>
        {none && <p className="field-error">{t("workouts.home.needOne")}</p>}
        <div className="wo-actions">
          <Button onClick={() => setList(homeChoices([]))}>{t("workouts.home.reset")}</Button>
          <Button onClick={onClose}>{t("workouts.cancel")}</Button>
          <Button variant="primary" busy={busy} disabled={none} onClick={() => void save()}>
            {t("workouts.save")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
