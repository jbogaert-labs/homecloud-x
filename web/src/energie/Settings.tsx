// The settings of Energy (admins): which sensor of Home Assistant plays which part. Every option
// shows the value and unit the sensor has now, so that the right one is easy to recognise. A
// chunk of its own, loaded when an admin opens it.
import { type FormEvent, type JSX, useEffect, useState } from "react";
import { errorText, t } from "../i18n";
import { Link } from "../links";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { candidates, type Config, getSensors, getSettings, saveSettings, type Sensor, sensorLabel, type Settings as SettingsData } from "./api";

const GROUPS: { id: string; roles: string[] }[] = [
  { id: "afname", roles: ["afname_vermogen", "afname_teller", "afname_teller_nacht"] },
  { id: "injectie", roles: ["injectie_vermogen", "injectie_teller", "injectie_teller_nacht"] },
  { id: "zon", roles: ["zon_vermogen", "zon_teller"] },
  { id: "piek", roles: ["kwartier", "maandpiek"] },
];

export default function Settings({ onSaved }: { onSaved: () => void }): JSX.Element {
  const [data, setData] = useState<SettingsData | null>(null);
  const [config, setConfig] = useState<Config | null>(null);
  const [sensors, setSensors] = useState<Sensor[] | null>(null);
  const [haError, setHaError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function loadSensors() {
    setHaError(null);
    setSensors(null);
    getSensors().then(
      (r) => setSensors(r.items),
      (e) => {
        setSensors([]);
        setHaError(errorText(e));
      },
    );
  }
  useEffect(() => {
    getSettings().then(
      (s) => {
        setData(s);
        setConfig(s.config);
        if (s.ha.configured) loadSensors();
        else setSensors([]);
      },
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, []);

  if (!data || !config) return <Spinner />;
  const kindOf = new Map(data.roles.map((r) => [r.id, r.kind]));

  async function submit(ev: FormEvent) {
    ev.preventDefault();
    if (!config) return;
    setBusy(true);
    try {
      await saveSettings(config);
      toast(t("energie.settings.saved"));
      onSaved();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }
  function choose(role: string, entity: string) {
    setConfig((c) => {
      if (!c) return c;
      const sensoren = { ...c.sensoren };
      if (entity) sensoren[role] = entity;
      else delete sensoren[role];
      return { ...c, sensoren };
    });
  }

  return (
    <form className="energie-settings" onSubmit={(e) => void submit(e)}>
      <h2>{t("energie.settings.title")}</h2>
      {!data.ha.configured && (
        <p className="energie-note">
          {t("energie.setup.niet_ingesteld")} <Link to="/beheer/plugins#plugin-energie">{t("energie.setup.link")}</Link>
        </p>
      )}
      {haError && (
        <p className="energie-alert" role="alert">
          {t("energie.settings.noHa")}
          <small>{haError}</small>
        </p>
      )}
      {sensors === null && <Spinner />}
      <p className="muted">{t("energie.settings.hint")}</p>
      {GROUPS.map((g) => (
        <fieldset key={g.id}>
          <legend>{t(`energie.settings.groups.${g.id as "afname"}`)}</legend>
          {g.roles.map((role) => {
            const chosen = config.sensoren[role] ?? "";
            const options = candidates(role, kindOf.get(role) ?? "vermogen", sensors ?? []);
            const known = options.some((s) => s.entity_id === chosen);
            return (
              <Field key={role} label={t(`energie.roles.${role as "zon_vermogen"}`)} hint={t(`energie.settings.hints.${role as "zon_vermogen"}`)}>
                {(p) => (
                  <select {...p} value={chosen} onChange={(e) => choose(role, e.target.value)}>
                    <option value="">{t("energie.settings.none")}</option>
                    {chosen && !known && <option value={chosen}>{t("energie.settings.gone", { id: chosen })}</option>}
                    {options.map((s) => (
                      <option key={s.entity_id} value={s.entity_id}>
                        {sensorLabel(s)}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
            );
          })}
        </fieldset>
      ))}
      <fieldset>
        <legend>{t("energie.settings.groups.oud")}</legend>
        <Field label={t("energie.settings.maxAge")} hint={t("energie.settings.maxAgeHint")}>
          {(p) => (
            <input
              {...p}
              type="number"
              min={30}
              max={3600}
              step={10}
              required
              value={config.max_leeftijd_s}
              onChange={(e) => setConfig({ ...config, max_leeftijd_s: Number(e.target.value) })}
            />
          )}
        </Field>
        <label className="energie-check">
          <input type="checkbox" checked={config.zelfde_meter} onChange={(e) => setConfig({ ...config, zelfde_meter: e.target.checked })} />
          <span>
            {t("energie.settings.sameMeter")}
            <br />
            <small className="muted">{t("energie.settings.sameMeterHint")}</small>
          </span>
        </label>
        <label className="energie-check">
          <input type="checkbox" checked={config.zon_stil_is_nul} onChange={(e) => setConfig({ ...config, zon_stil_is_nul: e.target.checked })} />
          <span>
            {t("energie.settings.sunSilent")}
            <br />
            <small className="muted">{t("energie.settings.sunSilentHint")}</small>
          </span>
        </label>
      </fieldset>
      <div className="energie-actions">
        <Button type="submit" variant="primary" busy={busy}>
          {t("energie.settings.save")}
        </Button>
        {data.ha.configured && (
          <Button type="button" onClick={loadSensors}>
            {t("energie.settings.reload")}
          </Button>
        )}
      </div>
    </form>
  );
}
