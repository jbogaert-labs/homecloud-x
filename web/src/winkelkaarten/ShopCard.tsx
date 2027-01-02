// De winkelkaart bij een boodschappenlijst (boodschappen/BoodschappenPage.tsx, alleen als de
// plugin thuis-winkelkaarten aan staat): op de naam van de lijst, of de kaart die je zelf koos.

import { type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { toast } from "../ui/toast";
import { API, type Cards, cardForList, colorOf, inkOn } from "./model";
import { ShowCard } from "./ShowCard";
import "./winkelkaarten.css";

export default function ShopCard({ listId, listName }: { listId: string; listName: string }): JSX.Element | null {
  const [data, setData] = useState<Cards | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    // Zonder kaarten of zonder antwoord: gewoon de lijst
    api.request<Cards>("GET", API).then(setData, () => undefined);
  }, []);
  if (!data?.items.length) return null;
  const card = cardForList(data, listId, listName);
  const color = card && colorOf(card);

  async function choose(value: string): Promise<void> {
    try {
      const r = await api.request<{ lists: Record<string, string> }>("PUT", `${API}/lijsten/${listId}`, { card_id: value === "auto" ? null : value });
      setData((d) => d && { ...d, lists: r.lists });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  return (
    <div className="card-row shop-card">
      {card && color && (
        <Button icon="receipt" style={{ backgroundColor: color, color: inkOn(color) }} onClick={() => setOpen(true)}>
          {t("winkelkaarten.shop.show", { name: card.title })}
        </Button>
      )}
      <details className="card-pick">
        <summary>{card ? t("winkelkaarten.shop.choose") : t("winkelkaarten.shop.pick")}</summary>
        <select aria-label={t("winkelkaarten.shop.choose")} value={data.lists[listId] ?? "auto"} onChange={(e) => void choose(e.target.value)}>
          <option value="auto">{t("winkelkaarten.shop.auto")}</option>
          <option value="">{t("winkelkaarten.shop.no")}</option>
          {data.items.map((c) => (
            <option key={c.id} value={c.id}>
              {c.title}
            </option>
          ))}
        </select>
      </details>
      {open && card && <ShowCard card={card} onClose={() => setOpen(false)} />}
    </div>
  );
}
