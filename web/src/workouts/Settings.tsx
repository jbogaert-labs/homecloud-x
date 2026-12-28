// Instellingen van Workouts (per gebruiker): kg of lb, lengte, geboortejaar en geslacht (voor
// BMI en energieverbruik), doel per week, de stang en schijven, de standaardrust en het geluid.
// En alles exporteren (csv of json). Reminders (time to weigh, a routine that ends) go through
// the notification centre.

import { type FormEvent, type JSX, useEffect, useState } from "react";
import { t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { download, fail } from "./api";
import { type Profile, reloadProfile, saveProfile } from "./meer";

const ACTIVITY = [1.2, 1.375, 1.55, 1.725, 1.9] as const;

function n(v: string): number | null {
  if (!v.trim()) return null;
  const x = Number(v.replace(",", "."));
  return Number.isFinite(x) ? x : null;
}

export function SettingsDialog({ onClose }: { onClose(): void }): JSX.Element {
  // The profile as the server has it, never the defaults the page shows while it loads: saving
  // those would wipe what was set before
  const [p, setP] = useState<Profile | null>(null);
  const [plates, setPlates] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    reloadProfile().then(
      (x) => {
        setP(x);
        setPlates(x.plates.join(" "));
      },
      (e) => {
        fail(e);
        onClose();
      },
    );
    // biome-ignore lint/correctness/useExhaustiveDependencies: only when the dialog opens
  }, []);

  async function submit(e: FormEvent): Promise<void> {
    e.preventDefault();
    if (!p) return;
    setBusy(true);
    try {
      const list = plates
        .split(/[\s;]+/)
        .map((x) => n(x))
        .filter((x): x is number => x !== null && x > 0);
      await saveProfile({ ...p, plates: list });
      onClose();
    } catch (err) {
      fail(err);
      setBusy(false);
    }
  }

  if (!p) {
    return (
      <Dialog title={t("workouts.settings.title")} onClose={onClose} size="m">
        <Spinner />
      </Dialog>
    );
  }
  const day = new Date().toISOString().slice(0, 10);
  return (
    <Dialog title={t("workouts.settings.title")} onClose={onClose} size="m">
      <form className="wo-form" onSubmit={(e) => void submit(e)}>
        <div className="wo-grid">
          <Field label={t("workouts.settings.unit")}>
            {(c) => (
              <select {...c} data-autofocus value={p.unit} onChange={(e) => setP({ ...p, unit: e.target.value as Profile["unit"] })}>
                <option value="kg">{t("workouts.settings.kg")}</option>
                <option value="lb">{t("workouts.settings.lb")}</option>
              </select>
            )}
          </Field>
          <Field label={t("workouts.settings.goal")}>
            {(c) => <input {...c} inputMode="numeric" value={p.goal_per_week} onChange={(e) => setP({ ...p, goal_per_week: Math.max(0, Math.min(14, n(e.target.value) ?? 0)) })} />}
          </Field>
          <Field label={t("workouts.settings.rest")}>
            {(c) => <input {...c} inputMode="numeric" value={p.rest_s} onChange={(e) => setP({ ...p, rest_s: Math.max(0, Math.min(900, n(e.target.value) ?? 0)) })} />}
          </Field>
          <label className="wo-check">
            <input type="checkbox" checked={p.sound} onChange={(e) => setP({ ...p, sound: e.target.checked })} />
            {t("workouts.settings.sound")}
          </label>
          <Field label={t("workouts.settings.bar", { unit: p.unit })}>
            {(c) => <input {...c} inputMode="decimal" value={p.bar_kg} onChange={(e) => setP({ ...p, bar_kg: Math.max(0, Math.min(50, n(e.target.value) ?? 0)) })} />}
          </Field>
          <Field label={t("workouts.settings.plates", { unit: p.unit })} hint={t("workouts.settings.platesHint")}>
            {(c) => <input {...c} value={plates} onChange={(e) => setPlates(e.target.value)} />}
          </Field>
        </div>
        <h3>{t("workouts.settings.body")}</h3>
        <div className="wo-grid">
          <Field label={t("workouts.settings.height")}>
            {(c) => <input {...c} inputMode="decimal" value={p.height_cm ?? ""} onChange={(e) => setP({ ...p, height_cm: n(e.target.value) })} />}
          </Field>
          <Field label={t("workouts.settings.born")}>
            {(c) => <input {...c} inputMode="numeric" value={p.birth_year ?? ""} onChange={(e) => setP({ ...p, birth_year: n(e.target.value) })} />}
          </Field>
          <Field label={t("workouts.settings.sex")}>
            {(c) => (
              <select {...c} value={p.sex} onChange={(e) => setP({ ...p, sex: e.target.value as Profile["sex"] })}>
                <option value="">–</option>
                <option value="m">{t("workouts.settings.male")}</option>
                <option value="v">{t("workouts.settings.female")}</option>
              </select>
            )}
          </Field>
          <Field label={t("workouts.settings.activity")}>
            {(c) => (
              <select {...c} value={p.activity} onChange={(e) => setP({ ...p, activity: Number(e.target.value) })}>
                {ACTIVITY.map((a, i) => (
                  <option key={a} value={a}>
                    {t(`workouts.settings.activities.a${i}` as "workouts.settings.activities.a0")}
                  </option>
                ))}
              </select>
            )}
          </Field>
        </div>
        <h3>{t("workouts.settings.reminders")}</h3>
        <p className="muted">{t("workouts.settings.remindersHint")}</p>
        <div className="wo-grid">
          <Field label={t("workouts.settings.remindWeigh")} hint={t("workouts.settings.remindOff")}>
            {(c) => (
              <input
                {...c}
                inputMode="numeric"
                value={p.remind_weigh_days}
                onChange={(e) => setP({ ...p, remind_weigh_days: Math.round(Math.max(0, Math.min(365, n(e.target.value) ?? 0))) })}
              />
            )}
          </Field>
          <Field label={t("workouts.settings.remindRoutine")} hint={t("workouts.settings.remindOff")}>
            {(c) => (
              <input
                {...c}
                inputMode="numeric"
                value={p.remind_routine_days}
                onChange={(e) => setP({ ...p, remind_routine_days: Math.round(Math.max(0, Math.min(60, n(e.target.value) ?? 0))) })}
              />
            )}
          </Field>
        </div>
        <h3>{t("workouts.settings.export")}</h3>
        <div className="wo-actions wo-actions-start">
          {(["sets", "weight", "measures", "json"] as const).map((w) => (
            <Button key={w} icon="download" onClick={() => void download(`/export?what=${w}`, `workouts-${w}-${day}.${w === "json" ? "json" : "csv"}`).catch(fail)}>
              {t(`workouts.settings.exports.${w}`)}
            </Button>
          ))}
        </div>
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
