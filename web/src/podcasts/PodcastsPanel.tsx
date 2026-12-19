// Muziek → Podcasts (plugin podcasts, docs/podcasts.md): abonneren met het adres van een
// RSS-feed (of een OPML-bestand), Verder luisteren, Nieuw, en per abonnement de afleveringen met
// automatisch downloaden. ?pv= is de weergave (leeg = Verder luisteren, "nieuw", "abonnementen"),
// ?podcast= het open abonnement.
//
// De speler onderaan is een eigen <audio>: het adres komt van POST …/play (een token, zodat
// de audio zonder login-kop laadt) en de plek gaat elke 15 s naar de server, en bij pauze,
// sluiten en het einde. Zo luister je op de telefoon of in de auto verder waar je hier stopte.

import { type FormEvent, type JSX, useCallback, useEffect, useRef, useState } from "react";
import { errorText, fmt, t } from "../i18n";
import { useQueryParam } from "../router";
import { Button, IconButton } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { Skeleton } from "../ui/Spinner";
import { toast } from "../ui/toast";
import * as pod from "./api";
import { fraction, nextSpeed, remaining, shouldSave, startAt } from "./progress";
import "./podcasts.css";

type View = "continue" | "new" | "feeds";
const VIEW_PARAM: Record<View, string | null> = { continue: null, new: "nieuw", feeds: "abonnementen" };

function parseView(v: string | null): View {
  if (v === "nieuw") return "new";
  if (v === "abonnementen") return "feeds";
  return "continue";
}

function fail(e: unknown): void {
  toast(errorText(e), { kind: "error" });
}

function Cover({ src, size = 56 }: { src?: string; size?: number }): JSX.Element {
  return (
    <span className="pod-cover" style={{ width: size, height: size }} aria-hidden="true">
      {src ? <img src={src} alt="" loading="lazy" width={size} height={size} /> : null}
    </span>
  );
}

// --- de speler ---

function Player({ episode, onClose, onChange }: { episode: pod.Playing; onClose(): void; onChange(e: pod.Episode): void }): JSX.Element {
  const audio = useRef<HTMLAudioElement>(null);
  const saved = useRef<{ at: number | null; time: number }>({ at: null, time: Date.now() });
  const [playing, setPlaying] = useState(false);
  const [pos, setPos] = useState(0);
  const [dur, setDur] = useState<number | null>(episode.duration_s);
  const [speed, setSpeed] = useState(() => Number(localStorage.getItem("podcasts.speed")) || 1);

  const save = useCallback(
    (force: boolean, keepalive = false) => {
      const el = audio.current;
      if (!el || !Number.isFinite(el.currentTime)) return;
      const position = Math.floor(el.currentTime);
      const elapsed = (Date.now() - saved.current.time) / 1000;
      if (!force && !shouldSave(position, saved.current.at, !el.paused, elapsed)) return;
      saved.current = { at: position, time: Date.now() };
      const duration = Number.isFinite(el.duration) ? Math.round(el.duration) : null;
      pod.saveProgress(episode.id, { position_s: position, duration_s: duration }, keepalive).then(onChange, () => {});
    },
    [episode.id, onChange],
  );

  useEffect(() => {
    const el = audio.current;
    if (!el) return;
    el.src = episode.url;
    el.playbackRate = speed;
    saved.current = { at: episode.position_s, time: Date.now() };
    const begin = () => {
      el.currentTime = startAt(episode.position_s, Number.isFinite(el.duration) ? el.duration : episode.duration_s);
      el.play().catch(() => {});
    };
    el.addEventListener("loadedmetadata", begin, { once: true });
    const away = () => save(true, true);
    window.addEventListener("pagehide", away);
    return () => {
      window.removeEventListener("pagehide", away);
      el.removeEventListener("loadedmetadata", begin);
      if (!el.paused || el.currentTime > 0) save(true, true);
      el.pause();
      el.removeAttribute("src");
    };
    // speed hoort hier niet: een andere snelheid laadt de aflevering niet opnieuw
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [episode.id, episode.url]);

  useEffect(() => {
    if (audio.current) audio.current.playbackRate = speed;
    localStorage.setItem("podcasts.speed", String(speed));
  }, [speed]);

  const toggle = () => {
    const el = audio.current;
    if (!el) return;
    if (el.paused) el.play().catch(fail);
    else el.pause();
  };
  const skip = (s: number) => {
    const el = audio.current;
    if (el) el.currentTime = Math.max(0, Math.min(el.currentTime + s, Number.isFinite(el.duration) ? el.duration : Infinity));
  };
  const left = remaining(pos, dur);

  return (
    <section className="pod-player" aria-label={t("podcasts.player.label")}>
      <audio
        ref={audio}
        preload="metadata"
        onPlay={() => setPlaying(true)}
        onPause={() => {
          setPlaying(false);
          save(true);
        }}
        onTimeUpdate={(e) => {
          setPos(e.currentTarget.currentTime);
          save(false);
        }}
        onDurationChange={(e) => Number.isFinite(e.currentTarget.duration) && setDur(e.currentTarget.duration)}
        onEnded={() => {
          setPlaying(false);
          saved.current = { at: null, time: Date.now() };
          pod.saveProgress(episode.id, { position_s: 0, played: true }).then(onChange, () => {});
        }}
      />
      <Cover src={episode.cover} size={48} />
      <div className="pod-player-main">
        <strong className="pod-ellipsis">{episode.title}</strong>
        <span className="muted pod-ellipsis">{episode.feed_title}</span>
        <div className="pod-seek">
          <span className="muted">{fmt.duration(pos)}</span>
          <input
            type="range"
            min={0}
            max={dur ?? 0}
            step={1}
            value={Math.min(pos, dur ?? 0)}
            aria-label={t("podcasts.player.seek")}
            onChange={(e) => {
              if (audio.current) audio.current.currentTime = Number(e.target.value);
            }}
          />
          <span className="muted">{left !== null ? `-${fmt.duration(left)}` : ""}</span>
        </div>
      </div>
      <div className="pod-player-buttons">
        <IconButton icon="history" label={t("podcasts.player.back")} onClick={() => skip(-15)} />
        <IconButton
          icon={playing ? "pause" : "play"}
          label={playing ? t("podcasts.player.pause") : t("podcasts.player.play")}
          onClick={toggle}
        />
        <IconButton icon="sync" label={t("podcasts.player.forward")} onClick={() => skip(30)} />
        <Button variant="ghost" aria-label={t("podcasts.player.speed")} onClick={() => setSpeed(nextSpeed(speed))}>
          {fmt.number(speed)}×
        </Button>
        <IconButton icon="chevron-down" label={t("podcasts.player.close")} onClick={onClose} />
      </div>
    </section>
  );
}

// --- een aflevering ---

function EpisodeRow({
  ep,
  showFeed,
  onPlay,
  onChange,
}: {
  ep: pod.Episode;
  showFeed: boolean;
  onPlay(ep: pod.Episode): void;
  onChange(ep: pod.Episode): void;
}): JSX.Element {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const run = (p: Promise<pod.Episode>) => {
    setBusy(true);
    p.then(onChange, fail).finally(() => setBusy(false));
  };
  const share = fraction(ep.position_s, ep.duration_s, ep.played);
  const left = ep.position_s > 0 && !ep.played ? remaining(ep.position_s, ep.duration_s) : null;
  const meta = [
    showFeed ? ep.feed_title : null,
    ep.published_at ? fmt.date(ep.published_at) : null,
    ep.duration_s ? fmt.duration(ep.duration_s) : null,
    left !== null ? t("podcasts.episode.left", { time: fmt.duration(left) }) : null,
    ep.played ? t("podcasts.episode.played") : null,
    ep.downloaded ? t("podcasts.episode.onServer") : null,
  ].filter(Boolean);
  return (
    <li className={ep.played ? "pod-episode played" : "pod-episode"}>
      {showFeed && <Cover src={ep.cover} size={48} />}
      <div className="pod-episode-main">
        <button type="button" className="link pod-episode-title" onClick={() => onPlay(ep)} aria-label={t("podcasts.episode.play", { title: ep.title })}>
          {ep.title}
        </button>
        <span className="muted">{meta.join(" · ")}</span>
        {share > 0 && share < 1 && (
          <span className="pod-bar" aria-hidden="true">
            <span style={{ width: `${Math.round(share * 100)}%` }} />
          </span>
        )}
        {ep.download_error && <span className="pod-error">{ep.download_error}</span>}
        {open && ep.description && <p className="pod-notes">{ep.description}</p>}
      </div>
      <div className="toolbar">
        <IconButton icon="play" label={ep.position_s > 0 && !ep.played ? t("podcasts.episode.resume", { time: fmt.duration(ep.position_s) }) : t("podcasts.episode.play", { title: ep.title })} onClick={() => onPlay(ep)} />
        {ep.description && <IconButton icon="info" label={t("podcasts.episode.notes")} pressed={open} onClick={() => setOpen(!open)} />}
        <IconButton
          icon={ep.played ? "restore" : "eye"}
          label={ep.played ? t("podcasts.episode.markNew") : t("podcasts.episode.markPlayed")}
          disabled={busy}
          onClick={() => run(pod.saveProgress(ep.id, { position_s: 0, played: !ep.played }))}
        />
        {ep.downloaded || ep.pinned ? (
          <IconButton
            icon="trash"
            label={ep.downloaded ? t("podcasts.episode.removeDownload") : t("podcasts.episode.downloading")}
            disabled={busy}
            onClick={() => run(pod.removeDownload(ep.id))}
          />
        ) : (
          <IconButton icon="download" label={t("podcasts.episode.download")} disabled={busy} onClick={() => run(pod.download(ep.id))} />
        )}
      </div>
    </li>
  );
}

function EpisodeList({
  items,
  showFeed,
  onPlay,
  onChange,
}: {
  items: pod.Episode[];
  showFeed: boolean;
  onPlay(ep: pod.Episode): void;
  onChange(ep: pod.Episode): void;
}): JSX.Element {
  return (
    <ul className="pod-episodes">
      {items.map((ep) => (
        <EpisodeRow key={ep.id} ep={ep} showFeed={showFeed} onPlay={onPlay} onChange={onChange} />
      ))}
    </ul>
  );
}

// --- een abonnement ---

function FeedView({
  id,
  onBack,
  onPlay,
  changed,
}: {
  id: string;
  onBack(): void;
  onPlay(ep: pod.Episode): void;
  changed: pod.Episode | null;
}): JSX.Element {
  const [feed, setFeed] = useState<pod.Feed | null>(null);
  const [items, setItems] = useState<pod.Episode[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(() => {
    pod.episodes(id).then(
      (page) => {
        setFeed(page.feed);
        setItems(page.items);
        setNext(page.next);
        setError(null);
      },
      (e) => setError(errorText(e)),
    );
  }, [id]);
  useEffect(load, [load]);
  useEffect(() => {
    if (changed) setItems((list) => list.map((e) => (e.id === changed.id ? { ...e, ...changed } : e)));
  }, [changed]);

  if (error) return <p role="alert">{error}</p>;
  if (!feed) return <Skeleton lines={5} />;

  const patch = (body: { auto_download?: boolean; keep?: number }) => {
    pod.patchFeed(feed.id, body).then(setFeed, fail);
  };
  const doRefresh = () => {
    setBusy("refresh");
    pod
      .refresh(feed.id)
      .then((f) => {
        toast(f.new ? t("podcasts.feed.refreshed", { n: f.new }) : t("podcasts.feed.noNew"));
        load();
      }, fail)
      .finally(() => setBusy(null));
  };
  const doUnsubscribe = async () => {
    const ok = await confirm({
      title: t("podcasts.feed.unsubscribe"),
      message: t("podcasts.feed.confirm", { title: feed.title }),
      confirm: t("podcasts.feed.unsubscribe"),
      danger: true,
    });
    if (!ok) return;
    pod.unsubscribe(feed.id).then(() => {
      toast(t("podcasts.feed.removed"));
      onBack();
    }, fail);
  };
  const more = () => {
    if (next === null) return;
    setBusy("more");
    pod
      .episodes(feed.id, next)
      .then((page) => {
        setItems((list) => [...list, ...page.items]);
        setNext(page.next);
      }, fail)
      .finally(() => setBusy(null));
  };

  return (
    <div className="pod-feed">
      <div className="music-toolbar">
        <Button icon="chevron-left" onClick={onBack}>
          {t("podcasts.feed.back")}
        </Button>
      </div>
      <header className="pod-feed-head">
        <Cover src={feed.cover} size={120} />
        <div>
          <h2>{feed.title}</h2>
          {feed.author && <p className="muted">{feed.author}</p>}
          {feed.description && <p className="pod-description">{feed.description}</p>}
          {feed.refresh_error && <p className="pod-error">{t("podcasts.feed.error", { error: feed.refresh_error })}</p>}
        </div>
      </header>
      <div className="music-toolbar">
        <label className="checkbox">
          <input type="checkbox" checked={feed.auto_download} onChange={(e) => patch({ auto_download: e.target.checked })} />
          {t("podcasts.feed.auto")}
        </label>
        {feed.auto_download && (
          <label title={t("podcasts.feed.keepHint")}>
            <span>{t("podcasts.feed.keep")}</span>
            <select value={feed.keep} onChange={(e) => patch({ keep: Number(e.target.value) })}>
              {[1, 2, 3, 5, 10, 20].map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </label>
        )}
        <Button icon="sync" busy={busy === "refresh"} onClick={doRefresh}>
          {t("podcasts.feed.refresh")}
        </Button>
        <Button
          icon="eye"
          onClick={() =>
            pod.allPlayed(feed.id).then(() => {
              load();
            }, fail)
          }
        >
          {t("podcasts.feed.allPlayed")}
        </Button>
        <Button icon="trash" variant="danger" onClick={() => void doUnsubscribe()}>
          {t("podcasts.feed.unsubscribe")}
        </Button>
      </div>
      <EpisodeList
        items={items}
        showFeed={false}
        onPlay={(ep) => onPlay({ ...ep, feed_title: feed.title, cover: feed.cover })}
        onChange={(ep) => setItems((list) => list.map((e) => (e.id === ep.id ? ep : e)))}
      />
      {next !== null && (
        <Button busy={busy === "more"} onClick={more}>
          {t("podcasts.feed.more")}
        </Button>
      )}
    </div>
  );
}

// --- abonnementen ---

function AddForm({ onAdded }: { onAdded(): void }): JSX.Element {
  const [url, setUrl] = useState("");
  const [auto, setAuto] = useState(true);
  const [busy, setBusy] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!url.trim()) return;
    setBusy(true);
    pod
      .subscribe(url.trim(), auto)
      .then((f) => {
        toast(t("podcasts.add.added", { title: f.title }));
        setUrl("");
        onAdded();
      }, fail)
      .finally(() => setBusy(false));
  };
  const opml = (f: File | undefined) => {
    if (!f) return;
    setBusy(true);
    pod
      .importOpml(f)
      .then((r) => {
        toast(t("podcasts.add.opmlDone", { n: r.added }));
        if (r.failed.length) toast(t("podcasts.add.opmlFailed", { n: r.failed.length }), { kind: "error" });
        onAdded();
      }, fail)
      .finally(() => {
        setBusy(false);
        if (file.current) file.current.value = "";
      });
  };
  return (
    <form className="music-toolbar pod-add" onSubmit={submit} aria-label={t("podcasts.add.title")}>
      <label>
        <span>{t("podcasts.add.url")}</span>
        <input
          type="url"
          name="podcast-url"
          inputMode="url"
          value={url}
          maxLength={2000}
          placeholder={t("podcasts.add.placeholder")}
          onChange={(e) => setUrl(e.target.value)}
        />
      </label>
      <label className="checkbox">
        <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />
        {t("podcasts.add.auto")}
      </label>
      <Button type="submit" variant="primary" busy={busy}>
        {t("podcasts.add.submit")}
      </Button>
      <input ref={file} type="file" accept=".opml,.xml,text/xml,text/x-opml" hidden onChange={(e) => opml(e.target.files?.[0])} />
      <Button icon="upload" disabled={busy} onClick={() => file.current?.click()}>
        {t("podcasts.add.opml")}
      </Button>
      <Button icon="download" onClick={() => pod.exportOpml().catch(fail)}>
        {t("podcasts.add.export")}
      </Button>
    </form>
  );
}

function Feeds({ onOpen }: { onOpen(id: string): void }): JSX.Element {
  const [list, setList] = useState<pod.Feed[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    pod.feeds().then(setList, (e) => setError(errorText(e)));
  }, []);
  useEffect(load, [load]);
  return (
    <>
      <AddForm onAdded={load} />
      {error && <p role="alert">{error}</p>}
      {!list && !error && <Skeleton lines={4} />}
      {list && !list.length && <EmptyState icon="audio" title={t("podcasts.views.feeds")}>{t("podcasts.empty.feeds")}</EmptyState>}
      {list && list.length > 0 && (
        <ul className="pod-feeds">
          {list.map((f) => (
            <li key={f.id}>
              <button type="button" className="pod-feed-card" onClick={() => onOpen(f.id)} aria-label={t("podcasts.feed.open", { title: f.title })}>
                <Cover src={f.cover} size={96} />
                <strong className="pod-ellipsis">{f.title}</strong>
                <span className="muted pod-ellipsis">
                  {[
                    t("podcasts.feed.episodes", { n: f.episodes }),
                    f.unplayed ? t("podcasts.feed.unplayed", { n: f.unplayed }) : null,
                    f.downloaded ? t("podcasts.feed.downloaded", { n: f.downloaded }) : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function Listing({
  view,
  onPlay,
  changed,
}: {
  view: "continue" | "new";
  onPlay(ep: pod.Episode): void;
  changed: pod.Episode | null;
}): JSX.Element {
  const [items, setItems] = useState<pod.Episode[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setItems(null);
    pod.listEpisodes(view).then(
      (list) => live && setItems(list),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [view]);
  useEffect(() => {
    if (changed) setItems((list) => list && list.map((e) => (e.id === changed.id ? { ...e, ...changed } : e)));
  }, [changed]);
  if (error) return <p role="alert">{error}</p>;
  if (!items) return <Skeleton lines={4} />;
  if (!items.length) return <p className="muted">{view === "continue" ? t("podcasts.empty.continue") : t("podcasts.empty.new")}</p>;
  return (
    <EpisodeList
      items={items}
      showFeed
      onPlay={onPlay}
      onChange={(ep) => setItems((list) => list && list.map((e) => (e.id === ep.id ? { ...e, ...ep } : e)))}
    />
  );
}

// --- de tab ---

export default function PodcastsPanel(): JSX.Element {
  const [viewParam, setView] = useQueryParam("pv");
  const [open, setOpen] = useQueryParam("podcast");
  const view = parseView(viewParam);
  const [playing, setPlaying] = useState<pod.Playing | null>(null);
  const [changed, setChanged] = useState<pod.Episode | null>(null);

  const start = (ep: pod.Episode) => {
    pod.play(ep.id).then((p) => setPlaying({ ...p, feed_title: p.feed_title ?? ep.feed_title, cover: p.cover ?? ep.cover }), fail);
  };

  return (
    <div className="podcasts">
      {!open && (
        <div className="pod-views" role="group" aria-label={t("podcasts.views.label")}>
          {(["continue", "new", "feeds"] as const).map((v) => (
            <Button key={v} variant={v === view ? "primary" : "default"} aria-pressed={v === view} onClick={() => setView(VIEW_PARAM[v], { replace: true })}>
              {t(`podcasts.views.${v}`)}
            </Button>
          ))}
        </div>
      )}
      {open ? (
        <FeedView key={open} id={open} onBack={() => setOpen(null)} onPlay={start} changed={changed} />
      ) : view === "feeds" ? (
        <Feeds onOpen={(id) => setOpen(id)} />
      ) : (
        <Listing view={view} onPlay={start} changed={changed} />
      )}
      {playing && <Player key={playing.id} episode={playing} onClose={() => setPlaying(null)} onChange={setChanged} />}
    </div>
  );
}
