// Lichaamsgewicht: een lijn door de tijd en importeren uit een csv (ook de export van wger:
// Gewicht → Exporteren).
//
// Several weigh-ins a day, each with its time. The chart shows the average of 7 and 30 days
// and the trend of the period on the screen.

import { type FormEvent, type JSX, useCallback, useEffect, useId, useRef, useState } from "react";
import { fmt, t } from "../i18n";
import { Button, IconButton } from "../ui/Button";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { fail, get, send, type Weight } from "./api";
import { type ExtraLine, LineChart } from "./charts";
import { shown, stored, todayIso, useProfile } from "./meer";
import { weightText } from "./Session";
import { average, DAY_MS, moment, moving, trend } from "./trend";

/** The periods of the chart in days; 0 = everything. */
const PERIODS = [0, 30, 90, 365] as const;

/** A day with its time, when it has one: "12 dec 2026, 07:30". */
export function dayText(day: string, time: string): string {
  const d = fmt.date(`${day}T12:00:00`);
  return time ? `${d}, ${time}` : d;
}

export function WeightView(): JSX.Element {
  const [rows, setRows] = useState<Weight[] | null>(null);
  const [day, setDay] = useState(todayIso());
  const [time, setTime] = useState("");
  const timeHint = useId();
  const [weight, setWeight] = useState("");
  const [note, setNote] = useState("");
  const [period, setPeriod] = useState<number>(0);
  const [busy, setBusy] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const profile = useProfile();
  const load = useCallback(() => {
    get<Weight[]>("/weight").then(setRows, fail);
  }, []);
  useEffect(load, [load]);

  async function add(e: FormEvent): Promise<void> {
    e.preventDefault();
    const w = stored(Number(weight.replace(",", ".")), profile.unit) ?? Number.NaN;
    if (!Number.isFinite(w) || w <= 0) return;
    setBusy(true);
    try {
      await send("PUT", "/weight", { day, time, weight: w, note });
      setWeight("");
      setNote("");
      load();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function importCsv(f: File): Promise<void> {
    try {
      const r = await send<{ added: number; updated: number; skipped: number }>("POST", "/weight/import", { text: await f.text() });
      toast(t("workouts.weight.imported", { added: r.added, updated: r.updated, skipped: r.skipped }));
      load();
    } catch (err) {
      fail(err);
    }
  }

  if (!rows) return <Spinner />;
  const kg = (v: number) => weightText(v, profile.unit);
  // In the unit of the profile, one decimal
  const amount = (v: number | null): string => (v === null ? "–" : t(profile.unit === "lb" ? "workouts.units.lb" : "workouts.units.kg", { v: fmt.number(Math.round(v * 10) / 10) }));
  const first = rows[0];
  const last = rows[rows.length - 1];
  const all = rows.map((w) => ({ x: moment(w.day, w.time), y: shown(w.weight, profile.unit) ?? 0, label: dayText(w.day, w.time), text: kg(w.weight) }));
  const now = Date.now();
  const from = period ? now - period * DAY_MS : Number.NEGATIVE_INFINITY;
  const points = all.filter((p) => p.x >= from);
  const line = trend(points);
  const firstPoint = points[0];
  const lastPoint = points[points.length - 1];
  const lines: ExtraLine[] = [];
  if (points.length > 1) {
    // The averages look back from every weigh-in, also to before the period on the screen
    lines.push({ key: "avg7", label: t("workouts.weight.avg7"), points: moving(all, 7).filter((p) => p.x >= from) });
    lines.push({ key: "avg30", label: t("workouts.weight.avg30"), points: moving(all, 30).filter((p) => p.x >= from) });
    if (line && firstPoint && lastPoint) {
      lines.push({ key: "trend", label: t("workouts.weight.trend"), points: [firstPoint, lastPoint].map((p) => ({ x: p.x, y: line.at(p.x) })) });
    }
  }
  const perWeek = line ? Math.round(line.perDay * 7 * 100) / 100 : null;
  return (
    <div className="wo-stack">
      <form className="wo-card wo-grid wo-entry" onSubmit={(e) => void add(e)}>
        <Field label={t("workouts.weight.day")}>{(c) => <input {...c} type="date" required value={day} onChange={(e) => setDay(e.target.value)} />}</Field>
        <Field label={t("workouts.weight.time")}>
          {(c) => <input {...c} aria-describedby={timeHint} type="time" value={time} onChange={(e) => setTime(e.target.value.slice(0, 5))} />}
        </Field>
        <Field label={`${t("workouts.weight.weight")} (${profile.unit})`}>
          {(c) => <input {...c} inputMode="decimal" required data-autofocus value={weight} onChange={(e) => setWeight(e.target.value)} />}
        </Field>
        <Field label={t("workouts.weight.note")}>{(c) => <input {...c} maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
        <div className="wo-actions wo-actions-start">
          <Button type="submit" variant="primary" busy={busy}>
            {t("workouts.weight.add")}
          </Button>
          <Button icon="upload" onClick={() => file.current?.click()}>
            {t("workouts.weight.import")}
          </Button>
        </div>
        <input
          ref={file}
          type="file"
          accept=".csv,text/csv,text/plain"
          hidden
          onChange={(e) => {
            const f = e.currentTarget.files?.[0];
            e.currentTarget.value = "";
            if (f) void importCsv(f);
          }}
        />
        <p id={timeHint} className="muted wo-entry-hint">
          {t("workouts.weight.timeHint")}
        </p>
      </form>
      {rows.length === 0 ? (
        <p className="muted">{t("workouts.weight.empty")}</p>
      ) : (
        <>
          {first && last && first !== last && (
            <p className="muted">
              {t("workouts.weight.change", {
                v: `${last.weight - first.weight >= 0 ? "+" : ""}${fmt.number(shown(Math.round((last.weight - first.weight) * 10) / 10, profile.unit) ?? 0)}`,
                unit: profile.unit,
                since: fmt.date(`${first.day}T12:00:00`),
              })}
            </p>
          )}
          <dl className="wo-stats">
            <div>
              <dt>{t("workouts.weight.avg7")}</dt>
              <dd>{amount(average(all, now, 7))}</dd>
            </div>
            <div>
              <dt>{t("workouts.weight.avg30")}</dt>
              <dd>{amount(average(all, now, 30))}</dd>
            </div>
            <div>
              <dt>{t("workouts.weight.trend")}</dt>
              <dd>{perWeek === null ? "–" : t("workouts.weight.perWeek", { v: `${perWeek > 0 ? "+" : ""}${fmt.number(perWeek)}`, unit: profile.unit })}</dd>
            </div>
          </dl>
          <label className="wo-check">
            {t("workouts.weight.period")}
            <select value={period} onChange={(e) => setPeriod(Number(e.target.value))}>
              {PERIODS.map((d) => (
                <option key={d} value={d}>
                  {t(`workouts.weight.periods.d${d}`)}
                </option>
              ))}
            </select>
          </label>
          {points.length === 0 ? (
            <p className="muted">{t("workouts.weight.nonePeriod")}</p>
          ) : (
            <LineChart title={t("workouts.weight.chart")} points={points} lines={lines} series={t("workouts.weight.weighIns")} />
          )}
          <section className="wo-card">
            <ul className="wo-list">
              {[...rows].reverse().map((w) => (
                <li key={w.id} className="wo-row wo-row-inline">
                  <span className="wo-row-title">{kg(w.weight)}</span>
                  <span className="muted">
                    {dayText(w.day, w.time)}
                    {w.note && ` · ${w.note}`}
                  </span>
                  <IconButton
                    icon="trash"
                    label={t("workouts.weight.remove", { day: dayText(w.day, w.time) })}
                    onClick={() => {
                      send("DELETE", `/weight/entry/${w.id}`).then(load, fail);
                    }}
                  />
                </li>
              ))}
            </ul>
          </section>
        </>
      )}
    </div>
  );
}
