// More settings of one camera (recorder 1.3.0), in the form of CameraAdmin.tsx: areas that do not
// count as motion, a weekly schedule, the timelapse and the webhook.

import { type JSX, type KeyboardEvent, type PointerEvent, useRef, useState } from "react";
import { locale, t } from "../i18n";
import { Button, IconButton } from "../ui/Button";
import { Field } from "../ui/Field";
import { type CameraConfig, liveUrl, type Schedule, type ScheduleBlock } from "./api";
import { cellAt, MASK_COLS, MASK_ROWS, moved, withCell } from "./mask";

const DAYS = [0, 1, 2, 3, 4, 5, 6];
function dayName(day: number, weekday: "short" | "long"): string {
  // 5 January 2026 is a Monday
  return new Intl.DateTimeFormat(locale() === "nl" ? "nl-BE" : "en-GB", { weekday, timeZone: "UTC" }).format(
    Date.UTC(2026, 0, 5 + day),
  );
}

function MaskEditor({
  cells,
  image,
  onChange,
}: {
  cells: number[];
  image: string | null;
  onChange: (c: number[]) => void;
}): JSX.Element {
  const box = useRef<HTMLDivElement>(null);
  const [cursor, setCursor] = useState(0);
  // While the pointer is down: does this stroke mask, or clear?
  const stroke = useRef<boolean | null>(null);
  const latest = useRef(cells);
  latest.current = cells;
  const set = (cell: number, on: boolean) => {
    const next = withCell(latest.current, cell, on);
    if (next === latest.current) return;
    latest.current = next;
    onChange(next);
  };
  const at = (e: PointerEvent) => {
    const r = box.current!.getBoundingClientRect();
    return cellAt((e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height);
  };
  const down = (e: PointerEvent<HTMLDivElement>) => {
    const cell = at(e);
    if (cell === null) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    stroke.current = !latest.current.includes(cell);
    setCursor(cell);
    set(cell, stroke.current);
  };
  const keys = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === " " || e.key === "Enter") {
      e.preventDefault();
      set(cursor, !cells.includes(cursor));
      return;
    }
    const next = moved(cursor, e.key);
    if (next === null) return;
    e.preventDefault();
    setCursor(next);
    box.current?.querySelector<HTMLElement>(`[data-cell="${next}"]`)?.focus();
  };
  return (
    <div className="camera-mask">
      <p className="camera-hint muted">{t("camera.extra.maskHint")}</p>
      <div className="camera-mask-image">
        {image ? (
          <img src={image} alt="" />
        ) : (
          <div className="camera-mask-empty muted">{t("camera.extra.maskNoImage")}</div>
        )}
        <div
          ref={box}
          className="camera-mask-grid"
          role="group"
          aria-label={t("camera.extra.mask")}
          onPointerDown={down}
          onPointerMove={(e) => {
            const cell = stroke.current === null ? null : at(e);
            if (cell !== null) set(cell, stroke.current!);
          }}
          onPointerUp={() => (stroke.current = null)}
          onPointerCancel={() => (stroke.current = null)}
          onKeyDown={keys}
        >
          {Array.from({ length: MASK_COLS * MASK_ROWS }, (_, i) => (
            <span
              key={i}
              data-cell={i}
              role="checkbox"
              aria-checked={cells.includes(i)}
              aria-label={t("camera.extra.maskCell", { row: Math.floor(i / MASK_COLS) + 1, col: (i % MASK_COLS) + 1 })}
              tabIndex={i === cursor ? 0 : -1}
            />
          ))}
        </div>
      </div>
      <Button disabled={cells.length === 0} onClick={() => onChange([])}>
        {t("camera.extra.maskClear")}
      </Button>
    </div>
  );
}

function ScheduleEditor({ value, onChange }: { value: Schedule; onChange: (s: Schedule) => void }): JSX.Element {
  const block = (i: number, patch: Partial<ScheduleBlock>) =>
    onChange({ ...value, blocks: value.blocks.map((b, j) => (j === i ? { ...b, ...patch } : b)) });
  const add = (): ScheduleBlock[] => [...value.blocks, { days: DAYS, from: "22:00", to: "07:00" }];
  return (
    <div className="camera-schedule">
      <label className="check">
        <input
          type="checkbox"
          checked={value.enabled}
          onChange={(e) =>
            onChange({ ...value, enabled: e.target.checked, blocks: value.blocks.length > 0 ? value.blocks : add() })
          }
        />{" "}
        {t("camera.extra.scheduleOn")}
      </label>
      {value.enabled && (
        <>
          <Field
            label={t("camera.extra.applies")}
            hint={value.applies === "all" ? t("camera.extra.appliesAllHint") : t("camera.extra.appliesNotifyHint")}
          >
            {(p) => (
              <select
                {...p}
                value={value.applies}
                onChange={(e) => onChange({ ...value, applies: e.target.value as Schedule["applies"] })}
              >
                <option value="all">{t("camera.extra.appliesAll")}</option>
                <option value="notify">{t("camera.extra.appliesNotify")}</option>
              </select>
            )}
          </Field>
          {value.blocks.map((b, i) => (
            <fieldset key={i} className="camera-block">
              <legend>{t("camera.extra.block", { n: i + 1 })}</legend>
              <div className="camera-days-pick">
                {DAYS.map((d) => (
                  <label key={d} className="check" title={dayName(d, "long")}>
                    <input
                      type="checkbox"
                      checked={b.days.includes(d)}
                      onChange={(e) =>
                        block(i, { days: DAYS.filter((x) => (x === d ? e.target.checked : b.days.includes(x))) })
                      }
                    />{" "}
                    {dayName(d, "short")}
                  </label>
                ))}
              </div>
              <div className="camera-row">
                <label>
                  {t("camera.recordings.from")}{" "}
                  <input type="time" required value={b.from} onChange={(e) => block(i, { from: e.target.value })} />
                </label>
                <label>
                  {t("camera.recordings.to")}{" "}
                  <input type="time" required value={b.to} onChange={(e) => block(i, { to: e.target.value })} />
                </label>
                {b.from >= b.to && (
                  <span className="muted">
                    {b.from === b.to ? t("camera.extra.wholeDay") : t("camera.extra.nextDay")}
                  </span>
                )}
                <IconButton
                  icon="trash"
                  label={t("camera.extra.blockRemove", { n: i + 1 })}
                  onClick={() => onChange({ ...value, blocks: value.blocks.filter((_, j) => j !== i) })}
                />
              </div>
            </fieldset>
          ))}
          <Button onClick={() => onChange({ ...value, blocks: add() })}>{t("camera.extra.blockAdd")}</Button>
        </>
      )}
    </div>
  );
}

export function CameraExtra({
  cam,
  mediaKey,
  onChange,
  onTestWebhook,
}: {
  cam: CameraConfig;
  /** For the picture under the masks; null while it is not there yet */
  mediaKey: string | null;
  onChange: (c: CameraConfig) => void;
  onTestWebhook: () => void;
}): JSX.Element {
  // One picture is enough to draw on
  const [tick] = useState(() => Date.now());
  const mask = cam.motion.mask ?? [];
  const schedule = cam.schedule ?? { enabled: false, applies: "all", blocks: [] };
  const lapse = cam.timelapse ?? { enabled: false, interval_s: 60, keep_days: 90 };
  const number = (key: "interval_s" | "keep_days", label: string, min: number, max: number) => (
    <Field label={label}>
      {(p) => (
        <input
          {...p}
          type="number"
          min={min}
          max={max}
          value={lapse[key]}
          onChange={(e) => onChange({ ...cam, timelapse: { ...lapse, [key]: Number(e.target.value) || min } })}
        />
      )}
    </Field>
  );
  return (
    <div className="camera-extra">
      <details>
        <summary>
          {t("camera.extra.mask")}
          {mask.length > 0 && <span className="muted"> · {t("camera.extra.maskCount", { n: mask.length })}</span>}
        </summary>
        <MaskEditor
          cells={mask}
          image={mediaKey && cam.has_password !== undefined ? liveUrl(mediaKey, cam.id, tick) : null}
          onChange={(cells) => onChange({ ...cam, motion: { ...cam.motion, mask: cells } })}
        />
      </details>
      <details>
        <summary>
          {t("camera.extra.schedule")}
          {schedule.enabled && <span className="muted"> · {t("camera.extra.on")}</span>}
        </summary>
        <ScheduleEditor value={schedule} onChange={(s) => onChange({ ...cam, schedule: s })} />
      </details>
      <details>
        <summary>
          {t("camera.lapse.title")}
          {lapse.enabled && <span className="muted"> · {t("camera.extra.on")}</span>}
        </summary>
        <p className="camera-hint muted">{t("camera.extra.lapseHint")}</p>
        <div className="camera-row">
          <label className="check">
            <input
              type="checkbox"
              checked={lapse.enabled}
              onChange={(e) => onChange({ ...cam, timelapse: { ...lapse, enabled: e.target.checked } })}
            />{" "}
            {t("camera.extra.lapseOn")}
          </label>
          {number("interval_s", t("camera.extra.lapseEvery"), 5, 3600)}
          {number("keep_days", t("camera.extra.lapseKeep"), 1, 3650)}
        </div>
      </details>
      <div className="camera-row">
        <label className="check">
          <input
            type="checkbox"
            checked={cam.webhook ?? false}
            onChange={(e) => onChange({ ...cam, webhook: e.target.checked })}
          />{" "}
          {t("camera.extra.webhook")}
        </label>
        {cam.webhook && <Button onClick={onTestWebhook}>{t("camera.extra.webhookTest")}</Button>}
      </div>
    </div>
  );
}
