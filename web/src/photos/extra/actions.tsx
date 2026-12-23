// De knoppen in de selectiebalk van Foto's zoals in PhotoPrism: favoriet maken, archiveren (of
// terugzetten in het archief) en de datum aanpassen (verschuiven of op één moment zetten), alles
// met één POST /photos/edit. Na afloop laadt de tijdlijn opnieuw (de server stuurt photos.changed,
// en onDone).

import { type JSX, useId, useState } from "react";
import { forgetFavorites } from "../../favorites/store";
import { errorText, t } from "../../i18n";
import { Button } from "../../ui/Button";
import { Dialog } from "../../ui/Dialog";
import { useShortcuts } from "../../ui/keys";
import { toast } from "../../ui/toast";
import { extraApi, type PhotoEdit } from "./api";
import { fromLocalInput, shiftMinutes } from "./dates";
import "./extra.css";

export interface SelectionActionsProps {
  ids: readonly string[];
  /** Op de pagina Archief: Terugzetten in plaats van Archiveren */
  archived: boolean;
  /** Na een wijziging (de selectie wissen, opnieuw laden) */
  onDone(): void;
  /** Een diavoorstelling van de selectie */
  onSlideshow?(): void;
  /** De scope van de sneltoetsen (zoals de pagina) */
  scope: string;
}

async function run(body: PhotoEdit, done: (n: number) => string, onDone: () => void): Promise<void> {
  try {
    const r = await extraApi.edit(body);
    if (body.favorite !== undefined) forgetFavorites();
    onDone();
    toast(done(r.done), { kind: "ok" });
  } catch (e) {
    toast(errorText(e), { kind: "error" });
  }
}

export function SelectionActions({ ids, archived, onDone, onSlideshow, scope }: SelectionActionsProps): JSX.Element {
  const [dating, setDating] = useState(false);
  const list = [...ids];
  const favorite = () => run({ ids: list, favorite: true }, (n) => t("photos_extra.select.favorited", { n }), onDone);
  const archive = () =>
    run(
      { ids: list, archive: !archived },
      (n) => t(archived ? "photos_extra.select.unarchived" : "photos_extra.select.archived", { n }),
      onDone,
    );
  const some = () => ids.length > 0;
  useShortcuts(
    [
      { combo: "f", label: t("photos_extra.keys.favorite"), run: () => void favorite(), when: some },
      { combo: "shift+a", label: t("photos_extra.keys.archive"), run: () => void archive(), when: some },
      { combo: "t", label: t("photos_extra.keys.date"), run: () => setDating(true), when: some },
    ],
    { scope },
  );
  return (
    <>
      <Button icon="star" onClick={() => void favorite()}>
        {t("photos_extra.select.favorite")}
      </Button>
      <Button icon={archived ? "restore" : "archive"} onClick={() => void archive()}>
        {t(archived ? "photos_extra.select.unarchive" : "photos_extra.select.archive")}
      </Button>
      <Button icon="calendar" onClick={() => setDating(true)}>
        {t("photos_extra.select.date")}
      </Button>
      {onSlideshow && (
        <Button icon="play" onClick={onSlideshow}>
          {t("photos_extra.select.slideshow")}
        </Button>
      )}
      {dating && (
        <DateDialog
          count={ids.length}
          onClose={() => setDating(false)}
          onSave={async (change) => {
            setDating(false);
            await run({ ids: list, ...change }, (n) => t("photos_extra.select.dated", { n }), onDone);
          }}
        />
      )}
    </>
  );
}

/** Verschuiven (dagen, uren, minuten; later of vroeger) of op één moment zetten. */
export function DateDialog({
  count,
  initial,
  onClose,
  onSave,
}: {
  count: number;
  /** "2024-06-01T12:30" voor het veld Datum en tijd */
  initial?: string;
  onClose(): void;
  onSave(change: { shift_minutes?: number; taken_at?: string }): void | Promise<void>;
}): JSX.Element {
  const [mode, setMode] = useState<"shift" | "set">(initial ? "set" : "shift");
  const [days, setDays] = useState("0");
  const [hours, setHours] = useState("0");
  const [minutes, setMinutes] = useState("0");
  const [later, setLater] = useState(true);
  const [moment, setMoment] = useState(initial ?? "");
  const [error, setError] = useState<string | null>(null);

  function save() {
    if (mode === "set") {
      if (!moment) return setError(t("photos_extra.date.nothing"));
      void onSave({ taken_at: fromLocalInput(moment) });
      return;
    }
    const shift = shiftMinutes(days, hours, minutes, later);
    if (!shift) return setError(t("photos_extra.date.nothing"));
    void onSave({ shift_minutes: shift });
  }

  return (
    <Dialog
      title={t("photos_extra.date.title", { n: count })}
      onClose={onClose}
      actions={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button variant="primary" onClick={save}>
            {t("photos_extra.date.confirm")}
          </Button>
        </>
      }
    >
      <form
        className="photo-date-form"
        onSubmit={(e) => {
          e.preventDefault();
          save();
        }}
      >
        <fieldset className="photo-date-mode">
          <label className="check">
            <input
              type="radio"
              name="mode"
              checked={mode === "shift"}
              onChange={() => setMode("shift")}
              data-autofocus
            />
            {t("photos_extra.date.shift")}
          </label>
          <label className="check">
            <input type="radio" name="mode" checked={mode === "set"} onChange={() => setMode("set")} />
            {t("photos_extra.date.set")}
          </label>
        </fieldset>
        {mode === "shift" ? (
          <>
            <p className="muted">{t("photos_extra.date.shiftHint")}</p>
            <div className="photo-date-shift">
              <NumberField label={t("photos_extra.date.days")} value={days} onChange={setDays} />
              <NumberField label={t("photos_extra.date.hours")} value={hours} onChange={setHours} />
              <NumberField label={t("photos_extra.date.minutes")} value={minutes} onChange={setMinutes} />
              <div className="field">
                <label htmlFor="photo-date-dir">{"\u00a0"}</label>
                <select
                  id="photo-date-dir"
                  value={later ? "later" : "earlier"}
                  onChange={(e) => setLater(e.target.value === "later")}
                >
                  <option value="later">{t("photos_extra.date.later")}</option>
                  <option value="earlier">{t("photos_extra.date.earlier")}</option>
                </select>
              </div>
            </div>
          </>
        ) : (
          <div className="field">
            <label htmlFor="photo-date-moment">{t("photos_extra.date.moment")}</label>
            <input
              id="photo-date-moment"
              type="datetime-local"
              step={1}
              min="1900-01-01T00:00"
              max="2100-12-31T23:59"
              value={moment}
              onChange={(e) => setMoment(e.target.value)}
            />
          </div>
        )}
        {error && <p role="alert">{error}</p>}
        <button type="submit" hidden />
      </form>
    </Dialog>
  );
}

function NumberField({ label, value, onChange }: { label: string; value: string; onChange(v: string): void }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="number"
        min={0}
        step={1}
        inputMode="numeric"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </div>
  );
}
