// Een voertuig, plant of winkelkaart delen (docs/thuis.md, "Sharing"): met een persoon of een groep, om te
// bekijken of om samen bij te houden. Alleen voor de eigenaar.

import { type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import "../share.css";
import { type Option, PersonPicker } from "../shares/PersonPicker";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { toast } from "../ui/toast";
import type { Item } from "./api";

interface HomeShare {
  id: string;
  name: string;
  group: boolean;
  user_id: string | null;
  group_id: string | null;
  permission: "read" | "write";
  notify: boolean;
}

export default function ShareDialog({ url, item, onClose }: { url: string; item: Pick<Item, "title" | "kind">; onClose: () => void }): JSX.Element {
  const [shares, setShares] = useState<HomeShare[]>([]);
  const [busy, setBusy] = useState(false);
  // Een winkelkaart heeft geen herinneringen, en wie haar krijgt hoeft haar meestal alleen te tonen
  const card = item.kind === "card";
  const fail = useCallback((e: unknown) => toast(errorText(e), { kind: "error" }), []);
  const failText = useCallback((message: string) => toast(message, { kind: "error" }), []);
  useEffect(() => {
    api.request<{ items: HomeShare[] }>("GET", `${url}/delen`).then((r) => setShares(r.items), fail);
  }, [url, fail]);

  async function put(target: { user_id?: string; group_id?: string }, permission: string, notify: boolean): Promise<boolean> {
    setBusy(true);
    try {
      setShares((await api.request<{ items: HomeShare[] }>("POST", `${url}/delen`, { ...target, permission, notify })).items);
      return true;
    } catch (e) {
      fail(e);
      return false;
    } finally {
      setBusy(false);
    }
  }
  const change = (s: HomeShare, permission: string, notify: boolean) => put(s.group ? { group_id: s.group_id! } : { user_id: s.user_id! }, permission, notify);
  async function stop(s: HomeShare) {
    await api.request("DELETE", `${url}/delen/${s.id}`).then(() => setShares((old) => old.filter((x) => x.id !== s.id)), fail);
  }

  return (
    <Dialog title={t("thuis.share.title", { name: item.title })} onClose={onClose}>
      <p className="muted">{t("thuis.share.intro")}</p>
      <PersonPicker
        exclude={{
          users: new Set(shares.flatMap((s) => (s.user_id ? [s.user_id] : []))),
          groups: new Set(shares.flatMap((s) => (s.group_id ? [s.group_id] : []))),
        }}
        busy={busy}
        onPick={(o: Option) => put(o.target, card ? "read" : "write", !card)}
        onError={failText}
      />
      {shares.length === 0 ? (
        <p className="muted">{t("thuis.share.none")}</p>
      ) : (
        <ul className="thuis-list">
          {shares.map((s) => (
            <li key={s.id}>
              <strong className="thuis-grow">{s.name}</strong>
              <select aria-label={t("thuis.share.right", { name: s.name })} value={s.permission} disabled={busy} onChange={(e) => void change(s, e.target.value, s.notify)}>
                <option value="write">{t("thuis.share.write")}</option>
                <option value="read">{t("thuis.share.read")}</option>
              </select>
              {!card && (
                <label className="check">
                  <input type="checkbox" checked={s.notify} disabled={busy} onChange={(e) => void change(s, s.permission, e.target.checked)} />
                  {t("thuis.share.notify")}
                </label>
              )}
              <Button variant="ghost" onClick={() => void stop(s)}>
                {t("thuis.share.stop")}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </Dialog>
  );
}
