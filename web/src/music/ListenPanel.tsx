// /muziek?tab=luisteren (18-12): luisterstatistieken, de drie slimme afspeellijsten en de
// koppeling met ListenBrainz. De periode (?dagen=7|30|365|0) geldt voor de statistieken en voor
// "Meest gespeeld"; "Lang niet gehoord" en "Nieuw toegevoegd" hebben hun eigen vaste regel
// (app/media/listens.py).

import { type FormEvent, type JSX, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { artistPath } from "../media";
import { useQueryParam } from "../router";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { Skeleton } from "../ui/Spinner";
import { toast } from "../ui/toast";
import {
  connectListenBrainz,
  disconnectListenBrainz,
  forgetListens,
  getListenBrainz,
  getListenStats,
  getSmart,
  type LinkState,
  type ListenStats,
  SMART_KINDS,
  type SmartKind,
  type SmartList,
} from "./listens";
import { AlbumGrid, enqueueWithToast, TrackList, type TrackRow, usePlayingNode } from "./parts";
import { player } from "./player";
import { artistName, newPlaylist, toQueue } from "./tracks";

export const PERIODS = [7, 30, 365, 0] as const;
export type Period = (typeof PERIODS)[number];
/** Zoveel nummers van elke slimme lijst op deze pagina; de rest op /muziek/slim/:kind. */
export const PREVIEW = 5;

export function parsePeriod(v: string | null): Period {
  const n = Number(v);
  return v !== null && (PERIODS as readonly number[]).includes(n) ? (n as Period) : 30;
}

export function smartPath(kind: SmartKind): string {
  return `/muziek/slim/${kind}`;
}

/** De regels van een slimme lijst voor TrackList: bij meest gespeeld en lang niet gehoord het
 * aantal keren in de eerste kolom, bij nieuw toegevoegd de plek. */
export function smartRows(list: SmartList, limit = list.items.length): TrackRow[] {
  return list.items.slice(0, limit).map((x, i) => ({
    key: `${x.track.node_id}:${i}`,
    track: x.track,
    number: list.kind === "recent" ? String(i + 1) : t("music.listening.timesPlayed", { n: x.plays }),
  }));
}

export function smartQueue(list: SmartList) {
  return list.items.map((x) => toQueue(x.track, x.album ? { title: x.album, cover: x.cover ?? null } : null));
}

/** Speel de lijst, bewaar hem als afspeellijst; voor het paneel en de pagina. */
export function SmartActions({ list }: { list: SmartList }): JSX.Element {
  return (
    <>
      <Button
        variant="primary"
        icon="play"
        disabled={!list.items.length}
        onClick={() => player.playItems(smartQueue(list), 0)}
        data-play-smart={list.kind}
      >
        {t("music.actions.play")}
      </Button>
      <Button
        icon="list"
        disabled={!list.items.length}
        onClick={() => void newPlaylist(list.items.map((x) => x.track.node_id))}
      >
        {t("music.listening.save")}
      </Button>
    </>
  );
}

function SmartBlock({ kind, days }: { kind: SmartKind; days: Period }): JSX.Element {
  const [list, setList] = useState<SmartList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const playing = usePlayingNode();
  const gen = useRef(0);
  const load = useCallback(() => {
    const g = ++gen.current;
    getSmart(kind, { limit: 100, days: kind === "most_played" ? days : 0 }).then(
      (x) => {
        if (g !== gen.current) return;
        setList(x);
        setError(null);
      },
      (e: unknown) => g === gen.current && setError(errorText(e)),
    );
  }, [kind, days]);
  useEffect(load, [load]);
  const rows = useMemo(() => (list ? smartRows(list, PREVIEW) : []), [list]);
  const heading = `music-smart-${kind}`;
  return (
    <section className="music-smart" aria-labelledby={heading} data-smart={kind}>
      <div className="music-smart-head">
        <h3 id={heading}>{t(`music.listening.kinds.${kind}`)}</h3>
        {list && <SmartActions list={list} />}
        {list && list.items.length > PREVIEW && (
          <Link to={smartPath(kind) + (kind === "most_played" && days ? `?dagen=${days}` : "")} className="btn ghost">
            {t("music.listening.showAll")}
          </Link>
        )}
      </div>
      <p className="muted">{t(`music.listening.kindText.${kind}`)}</p>
      {error && (
        <div role="alert" className="music-error">
          <p>{error}</p>
          <Button onClick={load}>{t("common.retry")}</Button>
        </div>
      )}
      {!list && !error && <Skeleton lines={2} />}
      {list && !list.items.length && <p className="muted">{t(`music.listening.kindEmpty.${kind}`)}</p>}
      {list && rows.length > 0 && (
        <TrackList
          rows={rows}
          label={t(`music.listening.kinds.${kind}`)}
          playing={playing}
          onPlay={(i) => player.playItems(smartQueue(list), i)}
          menu={(i) => [
            {
              id: "queue",
              label: t("music.actions.queue"),
              icon: "list",
              onSelect: () => enqueueWithToast([smartQueue(list)[i]]),
            },
          ]}
        />
      )}
    </section>
  );
}

function Summary({ stats }: { stats: ListenStats }): JSX.Element {
  const playing = usePlayingNode();
  const top: SmartList = { kind: "most_played", items: stats.top_tracks };
  return (
    <>
      <p className="music-listen-summary" data-listen-summary="">
        {[
          t("music.listening.plays", { n: stats.plays }),
          `${t("music.listening.time")}: ${fmt.duration(Math.round(stats.listened_ms / 1000))}`,
          t("music.listening.tracks", { n: stats.tracks }),
          t("music.listening.artists", { n: stats.artists }),
        ].join(" · ")}
      </p>
      {stats.top_tracks.length > 0 && (
        <section aria-labelledby="music-top-tracks">
          <h3 id="music-top-tracks">{t("music.listening.topTracks")}</h3>
          <TrackList
            rows={smartRows(top)}
            label={t("music.listening.topTracks")}
            playing={playing}
            onPlay={(i) => player.playItems(smartQueue(top), i)}
            menu={(i) => [
              {
                id: "queue",
                label: t("music.actions.queue"),
                icon: "list",
                onSelect: () => enqueueWithToast([smartQueue(top)[i]]),
              },
            ]}
          />
        </section>
      )}
      {stats.top_artists.length > 0 && (
        <section aria-labelledby="music-top-artists">
          <h3 id="music-top-artists">{t("music.listening.topArtists")}</h3>
          <ol className="music-top-artists">
            {stats.top_artists.map((a) => (
              <li key={a.key}>
                <Link to={artistPath(a.key)}>{artistName(a.name)}</Link>{" "}
                <span className="muted">{t("music.listening.timesPlayed", { n: a.plays })}</span>
              </li>
            ))}
          </ol>
        </section>
      )}
      {stats.top_albums.length > 0 && (
        <section aria-labelledby="music-top-albums">
          <h3 id="music-top-albums">{t("music.listening.topAlbums")}</h3>
          <AlbumGrid albums={stats.top_albums.map((x) => x.album)} label={t("music.listening.topAlbums")} />
        </section>
      )}
    </>
  );
}

function ListenBrainzBox(): JSX.Element {
  const [state, setState] = useState<LinkState | null>(null);
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    getListenBrainz().then(
      (s) => live && setState(s),
      (e: unknown) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, []);
  const fail = (e: unknown) => {
    const status = (e as { status?: unknown } | null)?.status;
    setError(status === 403 ? t("music.listening.lb.mainOnly") : errorText(e));
  };
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!token.trim()) return;
    setBusy(true);
    setError(null);
    try {
      setState(await connectListenBrainz(token.trim()));
      setToken("");
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  };
  const unlink = async () => {
    setBusy(true);
    try {
      await disconnectListenBrainz();
      setState({ connected: false, ok: true, waiting: 0, sent: 0 });
      toast(t("music.listening.lb.disconnected"), { kind: "ok" });
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  };
  const linked = state?.connected === true;
  return (
    <section className="music-lb" aria-labelledby="music-lb" data-listenbrainz="">
      <h3 id="music-lb">{t("music.listening.lb.title")}</h3>
      <p className="muted">{t("music.listening.lb.text")}</p>
      {!state && !error && <Skeleton lines={1} />}
      {linked && state && (
        <>
          <p>
            {t("music.listening.lb.connected", { name: state.username ?? "?" })}
            {" · "}
            {t("music.listening.lb.sent", { n: state.sent })}
            {state.waiting > 0 && ` · ${t("music.listening.lb.waiting", { n: state.waiting })}`}
            {state.last_sent_at && ` · ${t("music.listening.lb.lastSent", { when: fmt.relative(state.last_sent_at) })}`}
          </p>
          {!state.ok && (
            <p role="alert" className="field-error">
              {t("music.listening.lb.badToken")}
            </p>
          )}
          {state.ok && state.error === "rejected" && <p className="muted">{t("music.listening.lb.rejected")}</p>}
        </>
      )}
      {state && (!linked || !state.ok) && (
        <form className="stack" onSubmit={(e) => void submit(e)}>
          <Field label={t("music.listening.lb.token")} hint={t("music.listening.lb.tokenHelp")} error={error}>
            {(c) => (
              <input
                {...c}
                type="password"
                autoComplete="off"
                spellCheck={false}
                value={token}
                maxLength={100}
                onChange={(e) => setToken(e.target.value)}
              />
            )}
          </Field>
          <div>
            <Button type="submit" variant="primary" busy={busy} disabled={!token.trim()}>
              {t("music.listening.lb.connect")}
            </Button>
          </div>
        </form>
      )}
      {linked && (
        <p>
          <Button busy={busy} onClick={() => void unlink()}>
            {t("music.listening.lb.disconnect")}
          </Button>
        </p>
      )}
      {error && linked && state?.ok && (
        <p role="alert" className="field-error">
          {error}
        </p>
      )}
    </section>
  );
}

export default function ListenPanel(): JSX.Element {
  const [daysParam, setDays] = useQueryParam("dagen");
  const days = parsePeriod(daysParam);
  const [stats, setStats] = useState<ListenStats | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [round, setRound] = useState(0);
  useEffect(() => {
    let live = true;
    setStats(null);
    getListenStats(days).then(
      (s) => {
        if (!live) return;
        setStats(s);
        setError(null);
      },
      (e: unknown) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [days, round]);

  const forget = async () => {
    const ok = await confirm({
      title: t("music.listening.forget"),
      message: t("music.listening.forgetConfirm"),
      confirm: t("music.listening.forget"),
      danger: true,
    });
    if (!ok) return;
    try {
      await forgetListens();
      toast(t("music.listening.forgotten"), { kind: "ok" });
      setRound((r) => r + 1);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  };

  return (
    <div className="music-listen" key={round}>
      <div className="music-toolbar">
        <label>
          <span>{t("music.listening.period")}</span>
          <select
            value={String(days)}
            onChange={(e) => setDays(e.target.value === "30" ? null : e.target.value, { replace: true })}
          >
            {PERIODS.map((p) => (
              <option key={p} value={String(p)}>
                {t(`music.listening.periods.${p}`)}
              </option>
            ))}
          </select>
        </label>
      </div>
      {error && (
        <div role="alert" className="music-error">
          <p>{error}</p>
          <Button onClick={() => setRound((r) => r + 1)}>{t("common.retry")}</Button>
        </div>
      )}
      {!stats && !error && <Skeleton lines={2} />}
      {stats && !stats.plays && (
        <EmptyState icon="audio" title={t("music.listening.empty")}>
          <p>{t("music.listening.emptyText")}</p>
        </EmptyState>
      )}
      <h2 className="music-listen-title">{t("music.listening.smart")}</h2>
      {SMART_KINDS.map((k) => (
        <SmartBlock key={k} kind={k} days={days} />
      ))}
      {stats && stats.plays > 0 && <Summary stats={stats} />}
      <ListenBrainzBox />
      <p>
        <Button icon="trash" onClick={() => void forget()}>
          {t("music.listening.forget")}
        </Button>
      </p>
    </div>
  );
}
