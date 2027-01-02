// De code van een kaart op wit. Elke module krijgt een heel aantal beeldpunten van het scherm
// (devicePixelRatio): zo blijven alle balken even breed en leest een scanner ze.

import { type JSX, useEffect, useRef, useState } from "react";
import { t } from "../i18n";
import { CODE_NAMES, type Code } from "./codes";
import type { Matrix } from "./encode";

/** Breder heeft geen zin: een scanner aan de kassa moet de hele code in beeld krijgen. */
const MAX_LINEAR = 560;
const MAX_MATRIX = 380;

export function CodeView({ code, number, name, height = 150 }: { code: Code; number: string; name: string; height?: number }): JSX.Element {
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [matrix, setMatrix] = useState<Matrix | null>(null);
  const [failed, setFailed] = useState(false);
  const [tight, setTight] = useState(false);

  useEffect(() => {
    let old = false;
    setFailed(false);
    import("./encode").then(
      (m) => {
        if (old) return;
        try {
          setMatrix(m.encode(code, number));
        } catch {
          setMatrix(null);
          setFailed(true);
        }
      },
      () => !old && setFailed(true),
    );
    return () => {
      old = true;
    };
  }, [code, number]);

  useEffect(() => {
    const host = box.current;
    if (!matrix || !host) return;
    let old = false;
    const paint = async () => {
      const { pixels } = await import("./encode");
      const c = canvas.current;
      if (old || !c) return;
      const ratio = window.devicePixelRatio || 1;
      const room = Math.min(host.clientWidth, matrix.linear ? MAX_LINEAR : MAX_MATRIX) * ratio;
      const px = Math.max(1, Math.floor(room / (matrix.width + 2 * matrix.quiet)));
      const image = pixels(matrix, px, Math.round(height * ratio));
      c.width = image.width;
      c.height = image.height;
      c.style.width = `${image.width / ratio}px`;
      c.style.height = `${image.height / ratio}px`;
      c.getContext("2d")?.putImageData(new ImageData(image.data, image.width, image.height), 0, 0);
      c.dataset.ready = `${code}:${px}`;
      setTight(matrix.linear && px / ratio < 1);
    };
    void paint();
    const watch = new ResizeObserver(() => void paint());
    watch.observe(host);
    return () => {
      old = true;
      watch.disconnect();
    };
  }, [matrix, height, code]);

  return (
    <div ref={box} className="card-code">
      {failed ? <p role="alert">{t("winkelkaarten.show.failed")}</p> : <canvas ref={canvas} role="img" aria-label={t("winkelkaarten.show.code", { type: CODE_NAMES[code], name })} />}
      {tight && <p className="card-turn">{t("winkelkaarten.show.turn")}</p>}
    </div>
  );
}
