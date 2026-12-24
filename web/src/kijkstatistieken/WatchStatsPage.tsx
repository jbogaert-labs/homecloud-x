// /kijkstatistieken (plugin kijkstatistieken, docs/kijkstatistieken.md): who watched what, like
// Tautulli. The charts are those of Insights; the numbers come from routers/kijkstatistieken.py.

import { type JSX, type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
import { errorText, fmt, t } from "../i18n";
import type { Chart, Result } from "../insights/api";
import { ChartView, Kpi } from "../insights/charts";
import "../insights/insights.css";
import { Link } from "../links";
import { type RouteProps, useQueryParam } from "../router";
import { Button, IconButton } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { Tabs } from "../ui/Tabs";
import { toast } from "../ui/toast";
import {
  API,
  asked,
  DEFAULT_DAYS,
  daily,
  duration,
  MODES,
  type Mode,
  modeName,
  PERIODS,
  type Play,
  ranked,
  type Stats,
  type Title,
  weekdayName,
} from "./stats";
import "./watch.css";

const TABS = ["overzicht", "geschiedenis"] as const;
const fail = (e: unknown) => toast(errorText(e), { kind: "error" });

export default function WatchStatsPage({ params }: RouteProps): JSX.Element {
  const admin = useCurrentUser()?.role === "admin";
  const tab = params.tab === "geschiedenis" ? "geschiedenis" : "overzicht";
  const [days, setDays] = useQueryParam("dagen");
  const [who, setWho] = useQueryParam("kijker");
  const [viewers, setViewers] = useState<{ id: string; name: string }[]>([]);
  useEffect(() => {
    if (admin) api.request<typeof viewers>("GET", `${API}/kijkers`).then(setViewers, fail);
  }, [admin]);
  const query = asked(days, admin ? who : null);
  const kept = new URLSearchParams({ ...(days ? { dagen: days } : {}), ...(who ? { kijker: who } : {}) }).toString();

  return (
    <main className="ins-page ws-page">
      <PageTitle>{t("kijkstatistieken.title")}</PageTitle>
      <Tabs
        label={t("kijkstatistieken.title")}
        current={tab}
        tabs={TABS.map((id) => ({
          id,
          label: t(`kijkstatistieken.tabs.${id}`),
          href: `/kijkstatistieken/${id}${kept ? `?${kept}` : ""}`,
        }))}
      />
      <div className="ws-bar">
        <select
          value={days ?? DEFAULT_DAYS}
          onChange={(e) => setDays(e.target.value === DEFAULT_DAYS ? null : e.target.value)}
          aria-label={t("kijkstatistieken.period")}
        >
          {PERIODS.map((d) => (
            <option key={d} value={d}>
              {t(`kijkstatistieken.periods.d${d}`)}
            </option>
          ))}
        </select>
        {viewers.length > 1 && (
          <select
            value={who ?? ""}
            onChange={(e) => setWho(e.target.value || null)}
            aria-label={t("kijkstatistieken.viewer")}
          >
            <option value="">{t("kijkstatistieken.everyone")}</option>
            {viewers.map((v) => (
              <option key={v.id} value={v.id}>
                {v.name}
              </option>
            ))}
          </select>
        )}
      </div>
      {tab === "overzicht" ? <Overview query={query} admin={admin} /> : <History query={query} admin={admin} />}
    </main>
  );
}

function Tile({ title, wide, children }: { title: string; wide?: boolean; children: ReactNode }): JSX.Element {
  return (
    <section className={`ins-tile ws-tile${wide ? " ws-wide" : ""}`}>
      <header>
        <h3>{title}</h3>
      </header>
      <div className="ins-tile-body">{children}</div>
    </section>
  );
}

function Overview({ query, admin }: { query: string; admin: boolean }): JSX.Element {
  const [data, setData] = useState<Stats | null>(null);
  const [problem, setProblem] = useState("");
  useEffect(() => {
    let mine = true;
    setProblem("");
    api.request<Stats>("GET", `${API}?${query}`).then(
      (r) => mine && setData(r),
      (e) => mine && setProblem(errorText(e)),
    );
    return () => {
      mine = false;
    };
  }, [query]);

  if (problem) return <p role="alert">{problem}</p>;
  if (!data) return <Spinner />;
  if (!data.plays) return <Nothing />;
  const chart = (kind: Chart, result: Result) => <ChartView chart={kind} result={result} height={220} />;
  const number = (total: number, unit: Result["unit"]) => (
    <Kpi result={{ unit, rows: [], total, previous: null, bucket: null }} />
  );
  const per = { day: "perTime", week: "perWeek", month: "perMonth" } as const;
  return (
    <div className="ws-grid">
      <div className="ws-wide ws-numbers">
        <Tile title={t("kijkstatistieken.plays")}>{number(data.plays, "count")}</Tile>
        <Tile title={t("kijkstatistieken.hours")}>{number(data.hours, "hours")}</Tile>
        {admin && <Tile title={t("kijkstatistieken.viewers")}>{number(data.viewers_count, "count")}</Tile>}
      </div>
      <Tile title={t(`kijkstatistieken.${per[data.unit]}`)} wide>
        {chart("bar", daily(data))}
      </Tile>
      <Tile title={t("kijkstatistieken.movies")}>
        <Top items={data.movies} />
      </Tile>
      <Tile title={t("kijkstatistieken.shows")}>
        <Top items={data.shows} />
      </Tile>
      {data.videos.length > 0 && (
        <Tile title={t("kijkstatistieken.videos")}>
          <Top items={data.videos} />
        </Tile>
      )}
      {data.viewers.length > 1 && (
        <Tile title={t("kijkstatistieken.perViewer")}>
          {chart(
            "hbar",
            ranked(
              data.viewers.map((v) => [v.public ? t("kijkstatistieken.publicLink") : v.name, v.hours]),
              "hours",
            ),
          )}
        </Tile>
      )}
      <Tile title={t("kijkstatistieken.clients")}>
        {chart(
          "hbar",
          ranked(
            data.clients.map((c) => [c.name, c.hours]),
            "hours",
          ),
        )}
      </Tile>
      <Tile title={t("kijkstatistieken.modesTitle")}>
        {chart(
          "donut",
          ranked(
            MODES.filter((m) => data.modes[m]).map((m) => [modeName(m), data.modes[m] ?? 0]),
            "count",
          ),
        )}
      </Tile>
      {data.reasons.length > 0 && (
        <Tile title={t("kijkstatistieken.reasons")}>
          {chart(
            "hbar",
            ranked(
              data.reasons.map((r) => [t(`kijkstatistieken.why.${r.name}`), r.plays]),
              "count",
            ),
          )}
        </Tile>
      )}
      <Tile title={t("kijkstatistieken.hoursOfDay")}>
        {chart(
          "bar",
          ranked(
            data.hours_of_day.map((v, h) => [String(h).padStart(2, "0"), v]),
            "hours",
          ),
        )}
      </Tile>
      <Tile title={t("kijkstatistieken.weekdays")}>
        {chart(
          "bar",
          ranked(
            data.weekdays.map((v, d) => [weekdayName(d), v]),
            "hours",
          ),
        )}
      </Tile>
    </div>
  );
}

function Nothing(): JSX.Element {
  return (
    <p className="muted">
      {t("kijkstatistieken.empty")} {t("kijkstatistieken.emptyHint")}
    </p>
  );
}

function Top({ items }: { items: Title[] }): JSX.Element {
  if (!items.length) return <p className="ins-nodata">{t("kijkstatistieken.empty")}</p>;
  return (
    <ol className="ws-top">
      {items.map((x) => (
        <li key={x.title}>
          <span>{x.title}</span>
          <small className="muted">
            {t("kijkstatistieken.topMeta", {
              n: x.plays,
              hours: fmt.number(x.hours, { maximumFractionDigits: 1 }),
            })}
          </small>
        </li>
      ))}
    </ol>
  );
}

function History({ query, admin }: { query: string; admin: boolean }): JSX.Element {
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [mode, setMode] = useState<Mode | "">("");
  const [items, setItems] = useState<Play[] | null>(null);
  const [total, setTotal] = useState(0);
  const [more, setMore] = useState(false);
  const newest = useRef(0);
  useEffect(() => {
    const timer = setTimeout(() => setQ(text.trim()), 300);
    return () => clearTimeout(timer);
  }, [text]);

  const load = useCallback(
    async (offset: number) => {
      const mine = ++newest.current;
      const extra = new URLSearchParams({ q, mode, offset: String(offset) });
      try {
        const r = await api.request<{ items: Play[]; total: number; more: boolean }>(
          "GET",
          `${API}/geschiedenis?${query}&${extra}`,
        );
        if (mine !== newest.current) return;
        setItems((old) => (offset && old ? [...old, ...r.items] : r.items));
        setTotal(r.total);
        setMore(r.more);
      } catch (e) {
        fail(e);
      }
    },
    [query, q, mode],
  );
  useEffect(() => void load(0), [load]);

  const remove = async (p: Play) => {
    const ok = await confirm({
      title: t("kijkstatistieken.remove"),
      message: t("kijkstatistieken.removeText", { title: p.title, who: p.user }),
      confirm: t("kijkstatistieken.drop"),
      danger: true,
    });
    if (!ok) return;
    try {
      await api.request("DELETE", `${API}/${p.id}`);
      setItems((old) => old?.filter((x) => x.id !== p.id) ?? null);
      setTotal((n) => n - 1);
    } catch (e) {
      fail(e);
    }
  };

  const save = async () => {
    try {
      const url = URL.createObjectURL(await (await api.rawRequest(`${API}/csv?${query}`)).blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = "plays.csv";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (e) {
      fail(e);
    }
  };

  return (
    <>
      <div className="ws-bar">
        <input
          type="search"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={t("kijkstatistieken.search")}
          aria-label={t("kijkstatistieken.search")}
        />
        <select
          value={mode}
          onChange={(e) => setMode(e.target.value as Mode | "")}
          aria-label={t("kijkstatistieken.mode")}
        >
          <option value="">{t("kijkstatistieken.allModes")}</option>
          {MODES.map((m) => (
            <option key={m} value={m}>
              {modeName(m)}
            </option>
          ))}
        </select>
        <Button onClick={() => void save()}>{t("kijkstatistieken.csv")}</Button>
        <span className="muted">{t("kijkstatistieken.found", { n: total })}</span>
      </div>
      {!items && <Spinner />}
      {items?.length === 0 && <Nothing />}
      {!!items?.length && (
        <div className="table-wrap">
          <table className="table ws-table">
            <thead>
              <tr>
                <th>{t("kijkstatistieken.what")}</th>
                <th>{t("kijkstatistieken.when")}</th>
                {admin && <th>{t("kijkstatistieken.who")}</th>}
                <th>{t("kijkstatistieken.device")}</th>
                <th>{t("kijkstatistieken.mode")}</th>
                <th>{t("kijkstatistieken.watched")}</th>
                {admin && <th />}
              </tr>
            </thead>
            <tbody>
              {items.map((p) => (
                <tr key={p.id}>
                  <td className="ws-title">
                    {p.node_id ? <Link to={`/media/item/${p.node_id}`}>{p.title}</Link> : p.title}
                    {p.show && <small className="muted">{p.show}</small>}
                  </td>
                  <td className="ws-when">{fmt.dateTime(p.started_at)}</td>
                  {admin && (
                    <td>
                      {p.public ? t("kijkstatistieken.publicLink") : p.user}
                      {p.profile && <small className="muted">{p.profile}</small>}
                    </td>
                  )}
                  <td>
                    {p.client || "?"}
                    {p.ip && <small className="muted">{p.ip}</small>}
                  </td>
                  <td title={p.reasons.map((r) => t(`kijkstatistieken.why.${r}`)).join(", ") || undefined}>
                    {modeName(p.mode)}
                    {p.source && <small className="muted">{p.source}</small>}
                  </td>
                  <td>
                    {p.duration_ms
                      ? t("kijkstatistieken.watchedOf", {
                          played: duration(p.played_ms),
                          total: duration(p.duration_ms),
                        })
                      : duration(p.played_ms)}
                    {p.watched && <small className="muted">{t("kijkstatistieken.done")}</small>}
                  </td>
                  {admin && (
                    <td>
                      <IconButton
                        icon="trash"
                        label={`${t("kijkstatistieken.remove")}: ${p.title}`}
                        onClick={() => void remove(p)}
                      />
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {more && <Button onClick={() => void load(items?.length ?? 0)}>{t("kijkstatistieken.more")}</Button>}
    </>
  );
}
