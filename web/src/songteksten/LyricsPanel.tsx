// De songtekst in de muziekbalk (plugin songteksten). Lazy: alleen als de plugin aan staat en
// iemand het paneel opent (met het gebied songteksten), zodat de muziek er niets voor laadt. Met tijden (LRC): de regel die nu
// gezongen wordt licht op en schuift naar het midden; een klik op een regel springt ernaartoe.
// Scrolt de gebruiker zelf (wiel, aanraken, toetsen), dan volgt het paneel even niet
// (FOLLOW_PAUSE_MS). Zonder tijden: gewone tekst. Escape sluit het paneel.

import { type JSX, useEffect, useRef, useState } from "react";
import { errorText, t } from "../i18n";
import { activeLine, getLyrics, type Lyrics } from "./lyrics";
import { player } from "../music/player";
import "./songteksten.css";

/** Zo lang na zelf scrollen volgt het paneel de muziek niet. */
export const FOLLOW_PAUSE_MS = 4000;

type Load =
  | { state: "loading" }
  | { state: "error"; error: string }
  | { state: "ready"; lyrics: Lyrics };

function reducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    window.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true
  );
}

export default function LyricsPanel({
  id,
  nodeId,
  position,
  onClose,
}: {
  id: string;
  nodeId: string;
  /** Seconden in het nummer */
  position: number;
  onClose(): void;
}): JSX.Element {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const listRef = useRef<HTMLOListElement>(null);
  const userScroll = useRef(0);

  useEffect(() => {
    let live = true;
    setLoad({ state: "loading" });
    getLyrics(nodeId).then(
      (lyrics) => live && setLoad({ state: "ready", lyrics }),
      (e: unknown) => live && setLoad({ state: "error", error: errorText(e) }),
    );
    return () => {
      live = false;
    };
  }, [nodeId]);

  const lyrics = load.state === "ready" ? load.lyrics : null;
  const synced = lyrics?.synced === true;
  const active = synced && lyrics ? activeLine(lyrics.lines, position) : -1;

  // De regel die nu speelt naar het midden (niet als de gebruiker net zelf scrolde)
  useEffect(() => {
    const list = listRef.current;
    if (
      !list ||
      active < 0 ||
      Date.now() - userScroll.current < FOLLOW_PAUSE_MS
    )
      return;
    const el = list.children[active] as HTMLElement | undefined;
    if (!el || typeof list.scrollTo !== "function") return;
    const top =
      el.offsetTop - list.offsetTop - (list.clientHeight - el.clientHeight) / 2;
    list.scrollTo({
      top: Math.max(0, top),
      behavior: reducedMotion() ? "auto" : "smooth",
    });
  }, [active]);

  const touched = () => {
    userScroll.current = Date.now();
  };

  return (
    <div
      id={id}
      className="music-lyrics"
      role="region"
      aria-label={t("songteksten.label")}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          onClose();
        }
      }}
    >
      <div className="music-lyrics-head">
        <h2>{t("songteksten.label")}</h2>
      </div>
      {load.state === "loading" && (
        <p className="muted">{t("songteksten.loading")}</p>
      )}
      {load.state === "error" && (
        <p className="muted" role="alert">
          {load.error}
        </p>
      )}
      {lyrics && !lyrics.lines.length && (
        <div className="muted">
          <p>{t("songteksten.none")}</p>
          <p>{t("songteksten.hint")}</p>
        </div>
      )}
      {lyrics && lyrics.lines.length > 0 && (
        <ol
          ref={listRef}
          className={synced ? "music-lyrics-list synced" : "music-lyrics-list"}
          onWheel={touched}
          onTouchMove={touched}
          onKeyDown={touched}
          data-music="lyrics"
        >
          {lyrics.lines.map((line, i) => {
            const now = i === active;
            const key = `${i}:${line.ms ?? ""}`;
            if (!synced || line.ms === null) {
              return (
                <li key={key} className={line.text ? undefined : "gap"}>
                  {line.text}
                </li>
              );
            }
            const ms = line.ms;
            return (
              <li
                key={key}
                className={now ? "now" : i < active ? "past" : undefined}
              >
                <button
                  type="button"
                  aria-current={now ? "true" : undefined}
                  onClick={() => player.seek(ms / 1000)}
                >
                  {line.text || "♪"}
                </button>
              </li>
            );
          })}
        </ol>
      )}
      {lyrics?.synced === false && lyrics.lines.length > 0 && (
        <p className="muted music-lyrics-note">{t("songteksten.unsynced")}</p>
      )}
    </div>
  );
}
