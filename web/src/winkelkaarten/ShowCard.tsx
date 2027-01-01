// Een kaart aan de kassa: de code groot op wit, het nummer eronder, en het scherm blijft aan.

import { type JSX, type ReactNode, useEffect, useState } from "react";
import { api } from "../api";
import { t } from "../i18n";
import { browserWakeEnv, ScreenAwake } from "../player/wakelock";
import { thumbs } from "../thuis/api";
import { Dialog } from "../ui/Dialog";
import { CodeView } from "./CodeView";
import { readable } from "./codes";
import { API, type Card } from "./model";
import "./winkelkaarten.css";

/** Alleen voor jezelf: laatst gebruikt. Zonder verbinding niet erg, de kaart staat er al. */
function markUsed(id: string): void {
  void api.request("POST", `${API}/sync`, { changes: [{ id, op: "used" }] }).catch(() => undefined);
}

export function ShowCard({ card, onClose, children }: { card: Card; onClose(): void; children?: ReactNode }): JSX.Element {
  const [photo, setPhoto] = useState<string | null>(null);
  const { id } = card;
  const { foto, nummer, codetype, kaartnummer, notities } = card.data;
  useEffect(() => markUsed(id), [id]);
  useEffect(() => {
    const awake = new ScreenAwake(browserWakeEnv());
    awake.want(true);
    const back = () => awake.resume();
    document.addEventListener("visibilitychange", back);
    return () => {
      document.removeEventListener("visibilitychange", back);
      awake.want(false);
    };
  }, []);
  useEffect(() => {
    setPhoto(null);
    if (foto) thumbs([foto]).then((r) => setPhoto(r[foto] ?? null), () => undefined);
  }, [foto]);

  return (
    <Dialog title={card.title} onClose={onClose} size="full">
      <div className="card-show">
        <CodeView code={codetype} number={nummer} name={card.title} height={180} />
        <p className="card-number">{readable(kaartnummer || nummer)}</p>
        <p className="card-hint">{t("winkelkaarten.show.bright")}</p>
        {notities && <p className="card-notes">{notities}</p>}
        {photo && <img src={photo} alt={t("winkelkaarten.show.photo", { name: card.title })} />}
      </div>
      {children}
    </Dialog>
  );
}
