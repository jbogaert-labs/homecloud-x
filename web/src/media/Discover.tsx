// Media zoals Plex (19-12): de knoppen Op mijn lijst en Gezien, de info van TMDB (score, genres,
// regie en acteurs, als links naar de gefilterde bibliotheek), Meer zoals dit, Verras me en de
// extra rijen op de start. De aanroepen staan in ./discover.

import { type JSX, useCallback, useEffect, useState } from "react";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { toast } from "../ui/toast";
import { markWatched } from "./api";
import {
  type About,
  filterHref,
  getAbout,
  getHomeMore,
  getSurprise,
  type HomeMore,
  minutesUntil,
  type NameCount,
  setWatchlist,
  type WatchlistKind,
} from "./discover";
import { cardHref } from "./grid";
import { watchPath } from "./index";
import { CardRow } from "./rows/CardRow";
import type { Card } from "./types";

// --- de info van een titel ---

/** De info van een film of serie (null tot hij er is, of bij een fout: dan niets extra). */
export function useAbout(kind: WatchlistKind, id: string): [About | null, (a: About) => void] {
  const [about, setAbout] = useState<About | null>(null);
  useEffect(() => {
    let live = true;
    setAbout(null);
    getAbout(kind, id).then(
      (a) => live && setAbout(a),
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [kind, id]);
  return [about, setAbout];
}

/** Op mijn lijst: aan of uit (zoals de Watchlist van Plex). */
export function WatchlistButton({
  kind,
  id,
  on,
  onChange,
}: {
  kind: WatchlistKind;
  id: string;
  on: boolean;
  onChange(on: boolean): void;
}): JSX.Element {
  const [busy, setBusy] = useState(false);
  const toggle = useCallback(async () => {
    setBusy(true);
    try {
      const out = await setWatchlist(kind, id, !on);
      onChange(out.on_watchlist);
      toast(out.on_watchlist ? t("media.discover.watchlistAdded") : t("media.discover.watchlistRemoved"));
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }, [kind, id, on, onChange]);
  return (
    <Button icon="list" busy={busy} aria-pressed={on} onClick={() => void toggle()} data-watchlist="">
      {on ? t("media.discover.onWatchlist") : t("media.discover.addWatchlist")}
    </Button>
  );
}

/** Gezien of niet gezien markeren (één item, een seizoen of een hele serie). */
export function WatchedButton({
  watched,
  target,
  onDone,
  compact = false,
}: {
  watched: boolean;
  target: { node_ids: string[] } | { show_id: string; season?: number | null };
  onDone(): void;
  compact?: boolean;
}): JSX.Element {
  const [busy, setBusy] = useState(false);
  const run = useCallback(async () => {
    setBusy(true);
    try {
      await markWatched({ ...target, watched: !watched });
      onDone();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }, [target, watched, onDone]);
  const label = watched ? t("media.discover.markUnwatched") : t("media.discover.markWatched");
  return (
    <Button
      icon="eye"
      variant={compact ? "ghost" : "default"}
      busy={busy}
      onClick={() => void run()}
      data-mark-watched=""
      aria-label={compact ? label : undefined}
      title={compact ? label : undefined}
    >
      {compact ? null : label}
    </Button>
  );
}

/** Score, genres en makers onder de samenvatting. Genres en namen zijn links naar de
 * bibliotheek met dat filter, zoals in Plex. */
export function AboutFacts({ about, libraryId }: { about: About; libraryId: string }): JSX.Element | null {
  const directors = about.people.filter((p) => p.job === "director" || p.job === "creator");
  const cast = about.people.filter((p) => p.job === "cast").slice(0, 8);
  if (!about.genres.length && about.rating === null && !about.people.length) return null;
  return (
    <dl className="media-about" data-about="">
      {about.rating !== null && (
        <>
          <dt>{t("media.discover.rating")}</dt>
          <dd>
            <Icon name="star" size={16} />{" "}
            {t("media.discover.ratingValue", {
              value: fmt.number(about.rating, { minimumFractionDigits: 1, maximumFractionDigits: 1 }),
            })}
          </dd>
        </>
      )}
      {about.genres.length > 0 && (
        <>
          <dt>{t("media.discover.genres")}</dt>
          <dd className="media-chips">
            {about.genres.map((g) => (
              <Link key={g} to={filterHref(libraryId, { genre: g })} className="media-chip">
                {g}
              </Link>
            ))}
          </dd>
        </>
      )}
      {directors.length > 0 && (
        <>
          <dt>{directors[0]?.job === "creator" ? t("media.discover.creators") : t("media.discover.directors")}</dt>
          <dd className="media-chips">
            {directors.map((p) => (
              <Link key={p.name} to={filterHref(libraryId, { person: p.name })} className="media-chip">
                {p.name}
              </Link>
            ))}
          </dd>
        </>
      )}
      {cast.length > 0 && (
        <>
          <dt>{t("media.discover.cast")}</dt>
          <dd className="media-chips">
            {cast.map((p) => (
              <Link key={p.name} to={filterHref(libraryId, { person: p.name })} className="media-chip">
                {p.name}
              </Link>
            ))}
          </dd>
        </>
      )}
    </dl>
  );
}

/** Meer zoals dit: titels in je bibliotheken met dezelfde genres, regie of acteurs. */
export function SimilarRow({ about }: { about: About | null }): JSX.Element | null {
  if (!about || about.similar.length === 0) return null;
  return <CardRow id="similar" title={t("media.discover.similar")} cards={about.similar} />;
}

// --- Verras me (eigen idee) ---

const BEDTIME_KEY = "media.surprise.bedtime";

function savedBedtime(): string {
  try {
    return localStorage.getItem(BEDTIME_KEY) ?? "";
  } catch {
    return "";
  }
}

/** Verras me: een willekeurige film die je nog niet zag, eventueel met een genre en "uit voor"
 * een tijdstip (de duur past dan tot je gaat slapen). */
export function SurpriseButton({ libraryId, genres }: { libraryId?: string; genres?: NameCount[] }): JSX.Element {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button icon="bolt" onClick={() => setOpen(true)} data-surprise="">
        {t("media.discover.surprise")}
      </Button>
      {open && <SurpriseDialog libraryId={libraryId} genres={genres} onClose={() => setOpen(false)} />}
    </>
  );
}

function SurpriseDialog({
  libraryId,
  genres,
  onClose,
}: {
  libraryId?: string;
  genres?: NameCount[];
  onClose(): void;
}): JSX.Element {
  const [genre, setGenre] = useState("");
  const [bedtime, setBedtime] = useState(savedBedtime);
  const [unwatched, setUnwatched] = useState(true);
  const [busy, setBusy] = useState(false);
  const [pick, setPick] = useState<Card | null | undefined>(undefined);
  const roll = useCallback(async () => {
    setBusy(true);
    try {
      const minutes = bedtime ? minutesUntil(bedtime) : null;
      try {
        localStorage.setItem(BEDTIME_KEY, bedtime);
      } catch {
        // privé venster: dan niet onthouden
      }
      setPick(
        await getSurprise({
          library_id: libraryId,
          genre: genre || undefined,
          max_minutes: minutes !== null ? Math.min(1000, Math.max(10, minutes)) : undefined,
          unwatched,
        }),
      );
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }, [libraryId, genre, bedtime, unwatched]);
  const href = pick ? cardHref(pick) : null;
  return (
    <Dialog
      title={t("media.discover.surpriseTitle")}
      onClose={onClose}
      size="s"
      actions={
        <>
          <Button onClick={onClose}>{t("common.close")}</Button>
          <Button variant="primary" busy={busy} onClick={() => void roll()} data-roll="">
            {pick === undefined ? t("media.discover.surpriseGo") : t("media.discover.surpriseAgain")}
          </Button>
        </>
      }
    >
      <div className="media-surprise">
        {genres && genres.length > 0 && (
          <label>
            <span>{t("media.discover.genre")}</span>
            <select value={genre} onChange={(e) => setGenre(e.target.value)}>
              <option value="">{t("media.discover.anyGenre")}</option>
              {genres.map((g) => (
                <option key={g.name} value={g.name}>
                  {g.name}
                </option>
              ))}
            </select>
          </label>
        )}
        <label>
          <span>{t("media.discover.bedtime")}</span>
          <input type="time" value={bedtime} onChange={(e) => setBedtime(e.target.value)} />
        </label>
        <label className="media-check">
          <input type="checkbox" checked={unwatched} onChange={(e) => setUnwatched(e.target.checked)} />
          <span>{t("media.discover.onlyUnwatched")}</span>
        </label>
        {pick === null && <p role="status">{t("media.discover.surpriseNone")}</p>}
        {pick && (
          <div className="media-surprise-pick" role="status">
            <span className="media-poster" aria-hidden="true">
              {pick.poster ? <img src={pick.poster} alt="" decoding="async" /> : <Icon name="video" size={32} />}
            </span>
            <div>
              <strong>{pick.title}</strong>
              {pick.year ? <span className="muted"> ({pick.year})</span> : null}
              <div className="media-actions">
                {pick.node_id && (
                  <Link to={watchPath(pick.node_id)} className="btn primary" onClick={onClose}>
                    <Icon name="play" size={16} />
                    {t("media.itemPage.play")}
                  </Link>
                )}
                {href && (
                  <Link to={href} className="btn" onClick={onClose}>
                    {t("media.discover.details")}
                  </Link>
                )}
              </div>
            </div>
          </div>
        )}
      </div>
    </Dialog>
  );
}

// --- de extra rijen op de start ---

/** Op mijn lijst, Best beoordeeld en Omdat je … keek (apart geladen: de start blijft snel). */
export function HomeMoreRows({ reloadKey }: { reloadKey?: unknown }): JSX.Element | null {
  const [more, setMore] = useState<HomeMore | null>(null);
  useEffect(() => {
    let live = true;
    getHomeMore().then(
      (m) => live && setMore(m),
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [reloadKey]);
  if (!more) return null;
  return (
    <>
      {more.watchlist.length > 0 && (
        <CardRow id="watchlist" title={t("media.discover.watchlist")} cards={more.watchlist} />
      )}
      {more.because.length > 0 && more.because_title && (
        <CardRow id="because" title={t("media.discover.because", { title: more.because_title })} cards={more.because} />
      )}
      {more.top_rated.length > 0 && (
        <CardRow id="top-rated" title={t("media.discover.topRated")} cards={more.top_rated} />
      )}
    </>
  );
}
