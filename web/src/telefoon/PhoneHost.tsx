// Telefoon koppelen (plugin telefoon): staat in de schil (App.tsx) zolang de plugin aan staat.
//
// - De meldingen van je telefoon komen rechtsonder, zoals op de telefoon zelf: wegklikken (ook op
//   de telefoon), antwoorden, een knop van de melding, of alleen hier sluiten. Na 12 s gaan ze
//   vanzelf weg (niet zolang de muis erop staat of je antwoordt).
// - Dit tabblad meldt zich als speler voor de afstandsbediening (om de 25 s, en meteen als er iets
//   anders speelt) en voert de opdrachten voor dit tabblad uit (remote.ts).
// Beide zijn per browser uit te zetten op de pagina Telefoon (localStorage).
import { type JSX, useCallback, useEffect, useRef, useState } from "react";
import { useServerEvents } from "../events";
import { errorText, locale, t } from "../i18n";
import { navigate } from "../router";
import { Icon } from "../ui/Icon";
import { toast } from "../ui/toast";
import { type ControlIn, deletePlayer, type PhoneNote, putPlayer, sendCommand } from "./api";
import { browserName, execute, playerKind, playerState, readFacts, signature } from "./remote";
import { prefOn, TAB_SID } from "./prefs";
import "./telefoon.css";

const SHOW_MS = 12_000;
const MAX_CARDS = 4;
const BEAT_MS = 25_000;
const CHECK_MS = 2_000;

interface Card {
  id: string;
  deviceId: string;
  device: string;
  note: PhoneNote;
}


function NoteCard({ card, onClose }: { card: Card; onClose(): void }): JSX.Element {
  const [hover, setHover] = useState(false);
  const [reply, setReply] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { note } = card;

  useEffect(() => {
    if (hover || reply !== null) return;
    const id = setTimeout(onClose, SHOW_MS);
    return () => clearTimeout(id);
  }, [hover, reply, onClose]);

  const run = async (body: Parameters<typeof sendCommand>[1]) => {
    setBusy(true);
    try {
      await sendCommand(card.deviceId, body);
      onClose();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <li
      className="tf-card"
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      onFocus={() => setHover(true)}
      onBlur={() => setHover(false)}
    >
      <div className="tf-card-head">
        <span className="tf-card-avatar" aria-hidden="true">
          {(note.app_name || note.app || "?").slice(0, 1).toUpperCase()}
        </span>
        <span className="tf-card-app">
          {note.app_name || note.app}
          <span className="tf-card-device"> · {card.device}</span>
        </span>
        <button type="button" className="tf-card-x" aria-label={t("telefoon.toast.close")} onClick={onClose}>
          <Icon name="close" size={16} />
        </button>
      </div>
      <button
        type="button"
        className="tf-card-body"
        onClick={() => {
          navigate(`/telefoon?toestel=${encodeURIComponent(card.deviceId)}`);
          onClose();
        }}
      >
        {note.title && <strong className="tf-card-title">{note.title}</strong>}
        {note.text && <span className="tf-card-text">{note.text}</span>}
      </button>
      {reply !== null ? (
        <form
          className="tf-card-reply"
          onSubmit={(e) => {
            e.preventDefault();
            if (reply.trim()) void run({ kind: "reply", key: note.key, text: reply.trim() });
          }}
        >
          <input
            autoFocus
            value={reply}
            maxLength={2000}
            aria-label={t("telefoon.toast.replyLabel")}
            placeholder={t("telefoon.toast.replyLabel")}
            onChange={(e) => setReply(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setReply(null);
            }}
          />
          <button type="submit" className="btn primary" disabled={busy || !reply.trim()}>
            {t("telefoon.toast.send")}
          </button>
        </form>
      ) : (
        <div className="tf-card-actions">
          {note.can_reply && (
            <button type="button" className="btn ghost" onClick={() => setReply("")}>
              {t("telefoon.toast.reply")}
            </button>
          )}
          {note.actions.map((label, i) => (
            <button
              key={`${i}-${label}`}
              type="button"
              className="btn ghost"
              disabled={busy}
              onClick={() => void run({ kind: "action", key: note.key, index: i })}
            >
              {label}
            </button>
          ))}
          {note.can_dismiss && (
            <button
              type="button"
              className="btn ghost"
              disabled={busy}
              onClick={() => void run({ kind: "dismiss", key: note.key })}
            >
              {t("telefoon.toast.dismiss")}
            </button>
          )}
        </div>
      )}
    </li>
  );
}

/** De meldingen van de telefoon, rechtsonder. */
function NoteStack(): JSX.Element | null {
  const [cards, setCards] = useState<Card[]>([]);

  useServerEvents((e) => {
    if (e.type === "telefoon_melding") {
      if (!prefOn("toasts")) return;
      const d = e.data as { device_id?: string; device?: string; note?: PhoneNote };
      if (!d.device_id || !d.note?.key) return;
      const note = { ...d.note, actions: d.note.actions ?? [] };
      const id = `${d.device_id}|${note.key}`;
      setCards((old) =>
        [...old.filter((c) => c.id !== id), { id, deviceId: d.device_id as string, device: d.device ?? "", note }].slice(
          -MAX_CARDS,
        ),
      );
    } else if (e.type === "telefoon_melding_weg") {
      const d = e.data as { device_id?: string; key?: string };
      setCards((old) => old.filter((c) => c.id !== `${d.device_id}|${d.key}`));
    }
  });

  const close = useCallback((id: string) => setCards((old) => old.filter((c) => c.id !== id)), []);
  if (!cards.length) return null;
  return (
    <section className="tf-stack" aria-label={t("telefoon.toast.region")} aria-live="polite">
      <ol>
        {cards.map((c) => (
          <NoteCard key={c.id} card={c} onClose={() => close(c.id)} />
        ))}
      </ol>
    </section>
  );
}

/** Dit tabblad als speler: melden en opdrachten uitvoeren. */
function useRemoteTarget(): void {
  const last = useRef<string>("");
  const lastSent = useRef(0);

  const report = useCallback(async (force: boolean) => {
    if (!prefOn("player")) {
      // Net uitgezet in deze browser: uit de lijst van de anderen
      if (last.current !== "off") {
        last.current = "off";
        void deletePlayer(TAB_SID).catch(() => {});
      }
      return;
    }
    const state = playerState(readFacts(), Date.now());
    const body = {
      name: browserName(navigator.userAgent, locale() === "en"),
      kind: playerKind(navigator.userAgent, document.documentElement.classList.contains("tv")),
      page: document.title.slice(0, 200),
      ...state,
    };
    const sig = signature(body);
    if (!force && sig === last.current && Date.now() - lastSent.current < BEAT_MS) return;
    last.current = sig;
    lastSent.current = Date.now();
    try {
      await putPlayer(TAB_SID, body);
    } catch {
      // Geen verbinding: bij de volgende ronde opnieuw
      last.current = "";
    }
  }, []);

  useEffect(() => {
    void report(true);
    const id = setInterval(() => void report(false), CHECK_MS);
    const gone = () => {
      if (prefOn("player")) void deletePlayer(TAB_SID, true).catch(() => {});
    };
    window.addEventListener("pagehide", gone);
    return () => {
      clearInterval(id);
      window.removeEventListener("pagehide", gone);
      gone();
    };
  }, [report]);

  useServerEvents((e) => {
    if (e.type !== "telefoon_bediening" || e.data.target !== TAB_SID || !prefOn("player")) return;
    const cmd = e.data as unknown as ControlIn;
    void execute(cmd)
      .catch((err: unknown) => toast(errorText(err), { kind: "error" }))
      .finally(() => {
        // De nieuwe stand meteen (en na het laden nog eens)
        setTimeout(() => void report(true), 300);
        setTimeout(() => void report(true), 2500);
      });
  });
}

export default function PhoneHost(): JSX.Element | null {
  useRemoteTarget();
  return <NoteStack />;
}
