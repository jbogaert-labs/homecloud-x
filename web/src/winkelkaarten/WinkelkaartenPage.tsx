// /thuis/winkelkaarten/:id? (plugin thuis-winkelkaarten, docs/winkelkaarten.md): je kaarten, met
// favorieten en de laatst gebruikte vooraan. Een tik zet de code groot op het scherm.

import { type JSX, lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { errorText, loadAreas, t } from "../i18n";
import { Link } from "../links";
import { navigate, type RouteProps } from "../router";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { CardForm } from "./CardForm";
import { API, type Card, type Cards, colorOf, group, inkOn } from "./model";
import { ShowCard } from "./ShowCard";
import "./winkelkaarten.css";

const ShareDialog = lazy(() => Promise.all([import("../thuis/ShareDialog"), loadAreas(["thuis", "sharing"])]).then(([m]) => m));
const PAGE = "/thuis/winkelkaarten";
const fail = (e: unknown) => toast(errorText(e), { kind: "error" });

export default function WinkelkaartenPage({ params }: RouteProps): JSX.Element {
  const [data, setData] = useState<Cards | null>(null);
  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState<Card | "new" | null>(null);
  const [sharing, setSharing] = useState<Card | null>(null);
  const file = useRef<HTMLInputElement>(null);

  const load = useCallback(() => {
    api.request<Cards>("GET", API).then(setData, fail);
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    const back = () => document.visibilityState === "visible" && load();
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, [load]);

  const open = data?.items.find((c) => c.id === params.id) ?? null;
  const gone = !!data && !!params.id && !open;
  useEffect(() => {
    if (!gone) return;
    toast(t("winkelkaarten.show.gone"));
    navigate(PAGE, { replace: true });
  }, [gone]);

  // "Delen" in de Android-app opent deze pagina met ?delen=1
  const wantsShare = useRef(new URLSearchParams(window.location.search).has("delen"));
  useEffect(() => {
    if (!open || open.shared || !wantsShare.current) return;
    wantsShare.current = false;
    setSharing(open);
  }, [open]);

  const close = () => {
    navigate(PAGE);
    load(); // laatst gebruikt
  };

  async function favorite(card: Card): Promise<void> {
    await api.request<Cards>("POST", `${API}/sync`, { changes: [{ id: card.id, op: "favorite", on: !card.favorite }] }).then(setData, fail);
  }

  async function remove(card: Card): Promise<void> {
    const ok = await confirm({ title: t("winkelkaarten.show.removeTitle", { name: card.title }), message: t("winkelkaarten.show.removeShared"), confirm: t("winkelkaarten.show.remove"), danger: true });
    if (!ok) return;
    try {
      await api.request("DELETE", `${API}/${card.id}`);
      setData((d) => d && { ...d, items: d.items.filter((c) => c.id !== card.id) });
      navigate(PAGE, { replace: true });
    } catch (e) {
      fail(e);
    }
  }

  async function exportCards(): Promise<void> {
    try {
      const out = await api.request<unknown>("GET", `${API}/export`);
      const url = URL.createObjectURL(new Blob([JSON.stringify(out, null, 2)], { type: "application/json" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = "winkelkaarten.json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
    } catch (e) {
      fail(e);
    }
  }

  async function importCards(chosen: File | undefined): Promise<void> {
    if (!chosen) return;
    let body: { format?: unknown; cards?: unknown };
    try {
      body = JSON.parse(await chosen.text());
      if (body?.format !== "homecloud-x.winkelkaarten") throw new Error("format");
    } catch {
      toast(t("winkelkaarten.importBad"), { kind: "error" });
      return;
    }
    try {
      toast(t("winkelkaarten.imported", await api.request<{ added: number; skipped: number; invalid: number }>("POST", `${API}/import`, body)));
      load();
    } catch (e) {
      fail(e);
    }
  }

  const groups = group(data?.items ?? [], query);
  const sections = [
    ["favorites", groups.favorites],
    ["recent", groups.recent],
    ["rest", groups.rest],
  ] as const;
  const filled = sections.filter(([, cards]) => cards.length > 0);

  return (
    <main className="wide cards-page">
      <PageTitle
        actions={
          <Button variant="primary" icon="plus" onClick={() => setEditing("new")}>
            {t("winkelkaarten.add")}
          </Button>
        }
      >
        {t("winkelkaarten.title")}
      </PageTitle>
      {data === null && <Spinner />}
      {data?.items.length === 0 && (
        <EmptyState icon="receipt" title={t("winkelkaarten.title")} action={<Button onClick={() => setEditing("new")}>{t("winkelkaarten.add")}</Button>}>
          {t("winkelkaarten.empty")}
        </EmptyState>
      )}
      {data && data.items.length > 0 && (
        <>
          <input type="search" className="cards-search" aria-label={t("winkelkaarten.search")} placeholder={t("winkelkaarten.search")} value={query} onChange={(e) => setQuery(e.target.value)} />
          {filled.length === 0 && <p className="muted">{t("winkelkaarten.none")}</p>}
          {filled.map(([id, cards]) => (
            <section key={id} aria-labelledby={`cards-${id}`}>
              <h2 id={`cards-${id}`}>{t(id === "rest" && filled.length === 1 ? "winkelkaarten.all" : `winkelkaarten.${id}`)}</h2>
              <ul className="cards">
                {cards.map((c) => (
                  <li key={c.id}>
                    <Tile card={c} />
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </>
      )}
      {data && (
        <details className="cards-more">
          <summary>{t("winkelkaarten.more")}</summary>
          <div className="card-row">
            <Button icon="download" disabled={!data.items.some((c) => !c.shared)} onClick={() => void exportCards()}>
              {t("winkelkaarten.export")}
            </Button>
            <Button onClick={() => file.current?.click()}>{t("winkelkaarten.import")}</Button>
            <input
              ref={file}
              type="file"
              accept="application/json,.json"
              hidden
              onChange={(e) => {
                void importCards(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
          </div>
        </details>
      )}
      {open && (
        <ShowCard card={open} onClose={close}>
          <div className="dialog-actions card-actions">
            <Button icon="star" aria-pressed={open.favorite} onClick={() => void favorite(open)}>
              {open.favorite ? t("winkelkaarten.show.unfavorite") : t("winkelkaarten.show.favorite")}
            </Button>
            {(!open.shared || open.shared.write) && (
              <Button icon="rename" onClick={() => setEditing(open)}>
                {t("winkelkaarten.show.edit")}
              </Button>
            )}
            {!open.shared && (
              <>
                <Button icon="share" onClick={() => setSharing(open)}>
                  {t("winkelkaarten.show.share")}
                </Button>
                <Button icon="trash" onClick={() => void remove(open)}>
                  {t("winkelkaarten.show.remove")}
                </Button>
              </>
            )}
          </div>
        </ShowCard>
      )}
      {editing && (
        <CardForm
          card={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            load();
          }}
        />
      )}
      {sharing && (
        <Suspense fallback={null}>
          <ShareDialog url={`${API}/${sharing.id}`} item={sharing} onClose={() => setSharing(null)} />
        </Suspense>
      )}
    </main>
  );
}

function Tile({ card }: { card: Card }): JSX.Element {
  const color = colorOf(card);
  return (
    <Link to={`${PAGE}/${card.id}`} className="card-tile" style={{ backgroundColor: color, color: inkOn(color) }}>
      <strong>{card.title}</strong>
      <span>
        {card.favorite && <span aria-hidden="true">★ </span>}
        {card.shared && t("winkelkaarten.from", { name: card.shared.owner })}
      </span>
    </Link>
  );
}
