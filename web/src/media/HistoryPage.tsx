// /media/geschiedenis (19-12, zoals Geschiedenis en Year in Review van Plex): wat je zag, het
// laatst eerst, met bovenaan het jaaroverzicht (films, afleveringen, uren, je genres en series).
// Per profiel, net als de voortgang.

import { type JSX, useCallback, useEffect, useRef, useState } from "react";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import type { RouteProps } from "../router";
import { Button } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { PageTitle } from "../ui/PageTitle";
import { Skeleton } from "../ui/Spinner";
import { getHistory, getHistoryStats, type HistoryStats } from "./discover";
import { MediaGate } from "./Gate";
import { cardKey } from "./grid";
import { MEDIA_HOME } from "./index";
import { MediaCard } from "./Library";
import type { Card } from "./types";
import "./media.css";

const YEARS = 5;

function monthName(month: number): string {
  return new Intl.DateTimeFormat(document.documentElement.lang || undefined, { month: "long" }).format(
    new Date(2026, month - 1, 1),
  );
}

function Stats({ year, onYear }: { year: number; onYear(y: number): void }): JSX.Element {
  const [stats, setStats] = useState<HistoryStats | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setStats(null);
    setError(null);
    getHistoryStats(year).then(
      (s) => live && setStats(s),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [year]);
  const now = new Date().getFullYear();
  return (
    <section className="media-section media-year" aria-labelledby="media-year">
      <div className="media-season-head">
        <h2 id="media-year">{t("media.discover.yearTitle", { year: String(year) })}</h2>
        <label>
          <span className="sr-only">{t("media.discover.year")}</span>
          <select value={year} onChange={(e) => onYear(Number(e.target.value))} data-year="">
            {Array.from({ length: YEARS }, (_, i) => now - i).map((y) => (
              <option key={y} value={y}>
                {y}
              </option>
            ))}
          </select>
        </label>
      </div>
      {error && <p role="alert">{error}</p>}
      {!stats && !error && <Skeleton lines={2} />}
      {stats && (
        <>
          <ul className="media-stats" data-stats="">
            <li>
              <strong>{fmt.number(stats.movies)}</strong> {t("media.discover.statMovies")}
            </li>
            <li>
              <strong>{fmt.number(stats.episodes)}</strong> {t("media.discover.statEpisodes")}
            </li>
            {stats.videos > 0 && (
              <li>
                <strong>{fmt.number(stats.videos)}</strong> {t("media.discover.statVideos")}
              </li>
            )}
            <li>
              <strong>{fmt.number(stats.hours, { maximumFractionDigits: 1 })}</strong> {t("media.discover.statHours")}
            </li>
            {stats.busiest_month !== null && (
              <li>{t("media.discover.statBusiest", { month: monthName(stats.busiest_month) })}</li>
            )}
          </ul>
          {stats.top_genres.length > 0 && (
            <p>
              {t("media.discover.statGenres")} {fmt.list(stats.top_genres.map((g) => g.name))}
            </p>
          )}
          {stats.top_shows.length > 0 && (
            <p>
              {t("media.discover.statShows")}{" "}
              {fmt.list(stats.top_shows.map((s) => t("media.discover.showCount", { name: s.name, n: s.count })))}
            </p>
          )}
        </>
      )}
    </section>
  );
}

function History(): JSX.Element {
  const [year, setYear] = useState(() => new Date().getFullYear());
  const [cards, setCards] = useState<Card[] | null>(null);
  const [next, setNext] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const gen = useRef(0);
  const load = useCallback(async (before: string | null) => {
    const g = ++gen.current;
    setBusy(true);
    try {
      const page = await getHistory(before);
      if (g !== gen.current) return;
      setCards((old) => (before && old ? [...old, ...page.items] : page.items));
      setNext(page.next);
      setError(null);
    } catch (e) {
      if (g === gen.current) setError(errorText(e));
    } finally {
      if (g === gen.current) setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load(null);
  }, [load]);
  return (
    <main className="wide media-page">
      <PageTitle
        actions={
          <Link to={MEDIA_HOME} className="btn">
            {t("media.title")}
          </Link>
        }
      >
        {t("media.discover.history")}
      </PageTitle>
      <Stats year={year} onYear={setYear} />
      <section className="media-section" aria-labelledby="media-history">
        <h2 id="media-history">{t("media.discover.historyList")}</h2>
        {cards === null && !error && <Skeleton lines={3} />}
        {cards && cards.length === 0 && (
          <EmptyState icon="history" title={t("media.discover.historyEmpty")}>
            <p>{t("media.discover.historyEmptyText")}</p>
          </EmptyState>
        )}
        {cards && cards.length > 0 && (
          <ul className="media-history" data-history-list="">
            {cards.map((c, i) => (
              <li key={`${cardKey(c)}-${i}`}>
                <MediaCard card={c} index={i} tabbable />
              </li>
            ))}
          </ul>
        )}
        {error && (
          <div role="alert" className="media-error">
            <p>{error}</p>
            <Button onClick={() => void load(next)}>{t("common.retry")}</Button>
          </div>
        )}
        {next && !error && (
          <Button busy={busy} onClick={() => void load(next)} data-history-more="">
            {t("media.list.more")}
          </Button>
        )}
      </section>
    </main>
  );
}

export default function HistoryPage({ params }: RouteProps): JSX.Element {
  return <MediaGate params={params}>{() => <History />}</MediaGate>;
}
