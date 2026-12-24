// The live view of one camera: smooth video (live.ts) from the substream or the main stream, or one
// picture per second. The choice is kept per device. When the video does not work (an older
// recorder, a codec this browser cannot play, a stream that keeps breaking off), the pictures take
// over by themselves.

import { type JSX, type ReactNode, useEffect, useRef, useState } from "react";
import { t } from "../i18n";
import { type Camera, type CameraList, liveVideoUrl } from "./api";
import { canStream, playLive } from "./live";

const KEY = "camera.live";
const CHOICES = ["sub", "main", "images"] as const;
export type LiveChoice = (typeof CHOICES)[number];

export function liveChoice(): LiveChoice {
  try {
    const v = localStorage.getItem(KEY);
    return CHOICES.find((c) => c === v) ?? "sub";
  } catch {
    return "sub";
  }
}

export function LiveSelect({ value, onChange }: { value: LiveChoice; onChange: (v: LiveChoice) => void }): JSX.Element {
  return (
    <select
      aria-label={t("camera.live.label")}
      value={value}
      onChange={(e) => {
        const v = e.target.value as LiveChoice;
        try {
          localStorage.setItem(KEY, v);
        } catch {
          // private window: only for now
        }
        onChange(v);
      }}
    >
      {CHOICES.map((c) => (
        <option key={c} value={c}>
          {t(`camera.live.${c}`)}
        </option>
      ))}
    </select>
  );
}

function useVisible(): boolean {
  const [visible, setVisible] = useState(() => document.visibilityState === "visible");
  useEffect(() => {
    const on = () => setVisible(document.visibilityState === "visible");
    document.addEventListener("visibilitychange", on);
    return () => document.removeEventListener("visibilitychange", on);
  }, []);
  return visible;
}

/** The video; `children` (the pictures) until it plays, and for good when it does not work. */
export function LiveVideo({
  list,
  cam,
  quality,
  children,
}: {
  list: CameraList;
  cam: Camera;
  quality: "sub" | "main";
  children: ReactNode;
}): JSX.Element {
  const ref = useRef<HTMLVideoElement>(null);
  const visible = useVisible();
  const [playing, setPlaying] = useState(false);
  const [failed, setFailed] = useState<"codec" | "ended" | null>(() => (canStream() ? null : "codec"));
  // Always the newest key, without starting over when it changes
  const key = useRef(list.key);
  key.current = list.key;
  const id = cam.id;

  useEffect(() => {
    if (failed || !visible) return;
    let stop = () => {};
    let timer = 0;
    let misses = 0;
    const start = () => {
      const video = ref.current;
      if (!video) return;
      stop = playLive(video, liveVideoUrl(key.current, id, quality), {
        playing: () => {
          misses = 0;
          setPlaying(true);
        },
        end: (why) => {
          setPlaying(false);
          misses += 1;
          if (why === "codec" || misses >= 3) setFailed(why);
          else timer = window.setTimeout(start, misses * 1000);
        },
      });
    };
    start();
    return () => {
      window.clearTimeout(timer);
      stop();
      setPlaying(false);
    };
  }, [id, quality, visible, failed]);

  return (
    <div className="camera-smooth">
      {!failed && (
        <video
          ref={ref}
          className="camera-video"
          muted
          playsInline
          aria-label={t("camera.liveOf", { name: cam.name })}
          hidden={!playing}
        />
      )}
      {!playing && children}
      {failed && <p className="muted">{failed === "codec" ? t("camera.live.codec") : t("camera.live.failed")}</p>}
    </div>
  );
}
