// De camera: leest tot dezelfde code twee keer na elkaar hetzelfde geeft (Code 39 en ITF hebben
// geen controlecijfer, één misgelezen beeld zou een verkeerd nummer bewaren).

import { type JSX, useEffect, useRef } from "react";
import { t } from "../i18n";
import type { Scan } from "./decode";

const PAUSE_MS = 120;

export function Scanner({ onScan, onError }: { onScan(s: Scan): void; onError(message: string): void }): JSX.Element {
  const video = useRef<HTMLVideoElement>(null);
  const done = useRef({ onScan, onError });
  done.current = { onScan, onError };

  useEffect(() => {
    let stop = false;
    let stream: MediaStream | null = null;
    const off = () => {
      for (const track of stream?.getTracks() ?? []) track.stop();
    };
    (async () => {
      const { readVideo } = await import("./decode");
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment", width: { ideal: 1920 }, height: { ideal: 1080 } } });
      const v = video.current;
      if (stop || !v) return off();
      v.srcObject = stream;
      await v.play();
      let last = "";
      while (!stop) {
        const hit = v.videoWidth ? await readVideo(v) : null;
        if (stop) return;
        if (hit) {
          const key = `${hit.code}:${hit.number}`;
          if (key === last) {
            navigator.vibrate?.(60);
            done.current.onScan(hit);
            return;
          }
          last = key;
        }
        await new Promise((r) => setTimeout(r, PAUSE_MS));
      }
    })().catch(() => {
      if (!stop) done.current.onError(t("winkelkaarten.form.noCamera"));
    });
    return () => {
      stop = true;
      off();
    };
  }, []);

  return (
    <div className="card-scan">
      <video ref={video} muted playsInline />
      <p className="muted">{t("winkelkaarten.form.aim")}</p>
    </div>
  );
}
