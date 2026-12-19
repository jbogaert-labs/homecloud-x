// /media/serie/:id (fase 5, M2): een serie met haar seizoenen en afleveringen. Bovenaan één knop
// die verder gaat waar je was (of de eerste aflevering die je nog niet zag); elke aflevering is
// een link naar haar pagina, met de code (S01E02), de titel, de voortgang en "Gezien". Zonder
// seizoen (absolute nummering, Keuze 8) heet de groep "Afleveringen". media.item van de
// bibliotheek van de serie laadt de pagina opnieuw.

import { type JSX, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../api";
import { useReloadOn } from "../events";
import { errorText, fmt, lazyWithAreas, t } from "../i18n";
import { usePlugins } from "../plugins";
import { Link } from "../links";
import { navigate, type RouteProps, useRestoreScroll } from "../router";
import { Button } from "../ui/Button";
import NotFound from "../shellPages";
import { EmptyState } from "../ui/EmptyState";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Skeleton } from "../ui/Spinner";
import { getShow } from "./api";
import { MediaGate } from "./Gate";
import { cardHref, cardKey, episodeCode, nextEpisode, progressFraction, resumeAt } from "./grid";
import { libraryPath, watchPath } from "./index";
import { affectsLibrary } from "./library";
import { ShowMatchAction } from "./match/Actions";
import type { Card, ShowDetail } from "./types";
import { SeasonUpscaleButton } from "./UpscaleButton";
import { AboutFacts, SimilarRow, useAbout, WatchedButton, WatchlistButton } from "./Discover";
import { randomEpisode } from "./discover";
import "./media.css";

// Film- en serie-info (plugin filminfo): eigen chunk, alleen als de plugin aan staat
const FilmInfo = lazyWithAreas(() => import("../filminfo/FilmInfo"), ["filminfo"]);

function Episode({ card, show, onChanged }: { card: Card; show: string; onChanged(): void }): JSX.Element {
  const href = cardHref(card);
  const done = progressFraction(card.progress);
  const code = episodeCode(card.season, card.episode);
  // Zonder eigen titel heet een aflevering zoals de serie: dan alleen de code
  const own = card.title && card.title !== show ? card.title : "";
  const text = code && own ? t("media.card.episode", { code, title: own }) : code || card.title;
  return (
    <li className="media-episode">
      {href ? <Link to={href}>{text}</Link> : <span>{text}</span>}
      {card.watched && <span className="muted">{t("media.card.watched")}</span>}
      {done > 0 && !card.watched && (
        <span className="muted">{t("media.card.progress", { percent: fmt.percent(done) })}</span>
      )}
      {card.node_id && (
        <WatchedButton compact watched={card.watched} target={{ node_ids: [card.node_id] }} onDone={onChanged} />
      )}
    </li>
  );
}

function ShowView({ detail, reload }: { detail: ShowDetail; reload(): void }): JSX.Element {
  const { show, seasons } = detail;
  const next = nextEpisode(seasons);
  const nextCode = next ? episodeCode(next.card.season, next.card.episode) || next.card.title : "";
  const at = next?.resume ? resumeAt(next.card) : null;
  const total = seasons.reduce((n, s) => n + s.episodes.length, 0);
  const plugins = usePlugins();
  // Zoals Plex: score, genres, makers, Op mijn lijst, alles gezien en Meer zoals dit
  const [about, setAbout] = useAbout("show", show.id);
  const onWatchlist = useCallback((on: boolean) => about && setAbout({ ...about, on_watchlist: on }), [about, setAbout]);
  const all = seasons.flatMap((s) => s.episodes);
  const allWatched = all.length > 0 && all.every((c) => c.watched);
  const shuffle = useCallback(() => {
    const pick = randomEpisode(all);
    if (pick?.node_id) navigate(watchPath(pick.node_id));
  }, [all]);
  return (
    <main className="wide media-page media-show">
      <PageTitle
        actions={
          <Link to={libraryPath(show.library_id)} className="btn">
            {t("media.library")}
          </Link>
        }
      >
        {show.title}
      </PageTitle>
      <div className="media-item-head">
        <span className="media-poster media-item-poster" aria-hidden="true">
          {show.poster ? <img src={show.poster} alt="" decoding="async" /> : <Icon name="video" size={32} />}
        </span>
        <div className="media-item-main">
          <p className="media-meta muted">
            {[show.year ? String(show.year) : "", t("media.showPage.count", { n: total })].filter(Boolean).join(" · ")}
          </p>
          <div className="media-actions">
            {next?.card.node_id && (
              <Link to={watchPath(next.card.node_id, at ?? undefined)} className="btn primary" data-play="">
                <Icon name="play" size={16} />
                {next.resume ? t("media.showPage.resume", { code: nextCode }) : t("media.showPage.play", { code: nextCode })}
              </Link>
            )}
            {all.length > 1 && (
              <Button icon="sync" onClick={shuffle} data-shuffle="">
                {t("media.discover.shuffle")}
              </Button>
            )}
            {about && <WatchlistButton kind="show" id={show.id} on={about.on_watchlist} onChange={onWatchlist} />}
            {all.length > 0 && <WatchedButton watched={allWatched} target={{ show_id: show.id }} onDone={reload} />}
            {/* M8: een serie koppelen (alleen met schrijfrecht) */}
            <ShowMatchAction detail={detail} onChanged={reload} />
          </div>
          {show.overview && <p className="media-overview">{show.overview}</p>}
          {about && <AboutFacts about={about} libraryId={show.library_id} />}
        </div>
      </div>
      {plugins?.has("filminfo") && (
        <Suspense>
          <FilmInfo target="shows" id={show.id} />
        </Suspense>
      )}
      {total === 0 && <EmptyState icon="video" title={t("media.showPage.emptyTitle")} />}
      {seasons.map((s) => {
        const id = `media-season-${s.season ?? "x"}`;
        return (
          <section key={id} className="media-section" aria-labelledby={id}>
            <div className="media-season-head">
              <h2 id={id}>{s.season === null ? t("media.showPage.episodes") : t("media.showPage.season", { n: s.season })}</h2>
              <SeasonUpscaleButton nodeIds={s.episodes.flatMap((c) => (c.node_id ? [c.node_id] : []))} />
              <WatchedButton
                watched={s.episodes.every((c) => c.watched)}
                target={
                  s.season === null
                    ? { node_ids: s.episodes.flatMap((c) => (c.node_id ? [c.node_id] : [])) }
                    : { show_id: show.id, season: s.season }
                }
                onDone={reload}
              />
            </div>
            <ol className="media-episodes">
              {s.episodes.map((c) => (
                <Episode key={cardKey(c)} card={c} show={show.title} onChanged={reload} />
              ))}
            </ol>
          </section>
        );
      })}
      <SimilarRow about={about} />
    </main>
  );
}

function ShowLoader({ params }: RouteProps): JSX.Element {
  const id = params.id ?? "";
  const [detail, setDetail] = useState<ShowDetail | null>(null);
  const [error, setError] = useState<{ text: string; missing: boolean } | null>(null);
  const gen = useRef(0);

  const load = useCallback(async () => {
    const g = ++gen.current;
    try {
      const next = await getShow(id);
      if (g !== gen.current) return;
      setDetail(next);
      setError(null);
    } catch (e) {
      if (g !== gen.current) return;
      setError({ text: errorText(e), missing: e instanceof ApiError && (e.status === 404 || e.status === 422) });
    }
  }, [id]);

  useEffect(() => {
    setDetail(null);
    setError(null);
    void load();
  }, [load]);
  const libraryId = detail?.show.library_id ?? null;
  useReloadOn((e) => libraryId !== null && affectsLibrary(e, libraryId), () => void load(), 500);
  useRestoreScroll(detail !== null);

  if (error?.missing) return <NotFound params={params} />;
  if (detail) return <ShowView detail={detail} reload={() => void load()} />;
  return (
    <main className="wide media-page">
      {error ? <p role="alert">{error.text}</p> : <Skeleton lines={4} />}
    </main>
  );
}

export default function ShowPage({ params }: RouteProps): JSX.Element {
  return <MediaGate params={params}>{() => <ShowLoader params={params} />}</MediaGate>;
}
