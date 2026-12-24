// A camera's timelapse videos (recorder 1.3.0): one per day. Today's is made while it plays.

import { type JSX, useCallback, useEffect, useState } from "react";
import { errorText, fmt, t } from "../i18n";
import { IconButton } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Icon } from "../ui/Icon";
import { toast } from "../ui/toast";
import { type Camera, type CameraList, deleteTimelapse, type LapseDay, timelapse, timelapseUrl } from "./api";

function dayName(day: string): string {
  return fmt.date(new Date(`${day}T12:00:00`));
}

export function Timelapse({ list, cam, admin }: { list: CameraList; cam: Camera; admin: boolean }): JSX.Element | null {
  const [days, setDays] = useState<LapseDay[]>([]);
  const [day, setDay] = useState("");
  const load = useCallback(() => {
    // Without an answer there is simply no block: the rest of the page already shows the error
    timelapse(cam.id).then(
      (r) => {
        setDays(r.days);
        setDay((d) => (r.days.some((x) => x.day === d) ? d : ""));
      },
      () => {},
    );
  }, [cam.id]);
  useEffect(load, [load]);
  // The key changes every so often: keep the one the video started with
  const [key, setKey] = useState(list.key);

  if (days.length === 0 && !cam.timelapse) return null;
  const row = days.find((d) => d.day === day);

  const remove = async () => {
    if (!row) return;
    const ok = await confirm({
      title: t("camera.lapse.deleteTitle"),
      message: t("camera.lapse.deleteText", { day: dayName(row.day) }),
      confirm: t("camera.recordings.deleteConfirm"),
      danger: true,
    });
    if (!ok) return;
    try {
      await deleteTimelapse(cam.id, row.day);
      load();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  };

  return (
    <section className="camera-lapse" aria-labelledby="camera-lapse-title">
      <h2 id="camera-lapse-title">{t("camera.lapse.title")}</h2>
      {days.length === 0 ? (
        <p className="muted">{t("camera.lapse.none")}</p>
      ) : (
        <div className="camera-controls">
          <select
            aria-label={t("camera.lapse.pick")}
            value={day}
            onChange={(e) => {
              setKey(list.key);
              setDay(e.target.value);
            }}
          >
            <option value="">{t("camera.lapse.pick")}</option>
            {days.map((d) => (
              <option key={d.day} value={d.day}>
                {d.ready
                  ? t("camera.lapse.ready", { day: dayName(d.day), size: fmt.bytes(d.bytes) })
                  : t("camera.lapse.busy", { day: dayName(d.day), n: d.images })}
              </option>
            ))}
          </select>
          {row && (
            <>
              <a
                className="icon-button"
                href={timelapseUrl(list.key, cam.id, row.day, true)}
                download
                aria-label={t("camera.lapse.download", { day: dayName(row.day) })}
                title={t("camera.lapse.download", { day: dayName(row.day) })}
              >
                <Icon name="download" size={20} />
              </a>
              {admin && (
                <IconButton
                  icon="trash"
                  label={t("camera.lapse.delete", { day: dayName(row.day) })}
                  onClick={() => void remove()}
                />
              )}
            </>
          )}
        </div>
      )}
      {row && (
        <video
          key={row.day}
          className="camera-video"
          src={timelapseUrl(key, cam.id, row.day)}
          controls
          onLoadedMetadata={(e) => {
            e.currentTarget.scrollIntoView?.({ block: "nearest" });
            // Asked for by picking the day; muted autoplay would stop while it is out of view
            void e.currentTarget.play().catch(() => {});
          }}
          muted
          playsInline
        />
      )}
    </section>
  );
}
