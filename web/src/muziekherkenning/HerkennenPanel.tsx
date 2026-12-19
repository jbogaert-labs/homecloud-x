// Muziek → Herkennen (plugin muziekherkenning): welk nummer speelt er, en ontdekken zoals Spotify.
//
// - Luisteren neemt hooguit RECORD_S seconden op met de microfoon (MediaRecorder) en stuurt het
//   fragment naar de server; een gekozen bestand gaat er net zo heen (bron=bestand). De server
//   kiest AudD of AcoustID (api/app/routers/muziekherkenning.py).
// - Elk gevonden nummer: afspelen als het in je bibliotheek staat, anders zoeken op YouTube
//   (?tab=youtube&yt=…), en de artiest ontdekken.
// - Ontdekken (?artiest=<mbid>): gelijkaardige artiesten en de populairste nummers
//   (ListenBrainz), met een radio uit je eigen bibliotheek.
import {
  type ChangeEvent,
  type FormEvent,
  type JSX,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { errorText, t } from "../i18n";
import { Link } from "../links";
import { artistPath } from "../media";
import { player } from "../music/player";
import { navigate, useQueryParam } from "../router";
import { Button } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { Skeleton } from "../ui/Spinner";
import { toast } from "../ui/toast";
import * as H from "./api";
import "./muziekherkenning.css";

type Busy = null | "listen" | "recognize";

export default function HerkennenPanel(): JSX.Element {
  const [status, setStatus] = useState<H.Status | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [artistParam, setArtist] = useQueryParam("artiest");

  useEffect(() => {
    H.status().then(setStatus, (e) => setError(errorText(e)));
  }, []);

  if (error) return <p className="error">{error}</p>;
  if (!status) return <Skeleton lines={3} />;
  if (artistParam && /^[0-9a-f-]{36}$/i.test(artistParam)) {
    return (
      <ArtistDiscover
        key={artistParam}
        mbid={artistParam}
        status={status}
        onBack={() => setArtist(null)}
      />
    );
  }
  return (
    <div className="mh">
      {status.audd || status.acoustid ? (
        <Listen status={status} openArtist={(m) => setArtist(m)} />
      ) : (
        <EmptyState
          icon="mic"
          title={t("muziekherkenning.setup.title")}
          action={
            <Link to="/beheer/plugins">{t("muziekherkenning.setup.link")}</Link>
          }
        >
          {t("muziekherkenning.setup.text")}
        </EmptyState>
      )}
      <ArtistSearch openArtist={(m) => setArtist(m)} />
    </div>
  );
}

// --- herkennen ----------------------------------------------------------------------------------

function Listen({
  status,
  openArtist,
}: {
  status: H.Status;
  openArtist(mbid: string): void;
}): JSX.Element {
  const [busy, setBusy] = useState<Busy>(null);
  const [left, setLeft] = useState(0);
  const [result, setResult] = useState<H.Recognized | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [items, setItems] = useState<H.HistoryItem[] | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const file = useRef<HTMLInputElement>(null);

  const reload = useCallback(() => {
    H.history().then(setItems, () => setItems([]));
  }, []);
  useEffect(reload, [reload]);

  // Weg van de pagina: de microfoon dicht
  useEffect(
    () => () => {
      const r = recorder.current;
      if (r && r.state !== "inactive") r.stop();
    },
    [],
  );

  const send = useCallback(
    async (clip: Blob, bron: "opname" | "bestand") => {
      setBusy("recognize");
      setError(null);
      try {
        const found = await H.recognize(clip, bron);
        setResult(found);
        if (!found.matches.length) setError(t("muziekherkenning.listen.none"));
        reload();
      } catch (e) {
        setError(errorText(e));
      } finally {
        setBusy(null);
      }
    },
    [reload],
  );

  async function listen() {
    const type = H.recorderType();
    if (type === undefined || !navigator.mediaDevices?.getUserMedia) {
      setError(t("muziekherkenning.listen.unsupported"));
      return;
    }
    let stream: MediaStream;
    try {
      // Geen ruisonderdrukking of echo-onderdrukking: die halen juist de muziek weg
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: false,
          noiseSuppression: false,
          autoGainControl: false,
        },
      });
    } catch {
      setError(t("muziekherkenning.listen.noMic"));
      return;
    }
    const chunks: Blob[] = [];
    const rec = new MediaRecorder(
      stream,
      type ? { mimeType: type } : undefined,
    );
    recorder.current = rec;
    let timer = 0;
    rec.ondataavailable = (e) => {
      if (e.data.size) chunks.push(e.data);
    };
    rec.onstop = () => {
      window.clearInterval(timer);
      for (const track of stream.getTracks()) track.stop();
      recorder.current = null;
      const clip = new Blob(chunks, {
        type: rec.mimeType || type || "audio/webm",
      });
      if (clip.size) void send(clip, "opname");
      else setBusy(null);
    };
    setError(null);
    setResult(null);
    setBusy("listen");
    setLeft(H.RECORD_S);
    const end = Date.now() + H.RECORD_S * 1000;
    timer = window.setInterval(() => {
      const s = Math.max(0, Math.ceil((end - Date.now()) / 1000));
      setLeft(s);
      if (s === 0 && rec.state !== "inactive") rec.stop();
    }, 250);
    rec.start();
  }

  function stop() {
    const r = recorder.current;
    if (r && r.state !== "inactive") r.stop();
  }

  function picked(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (f) void send(f, "bestand");
  }

  async function clear() {
    try {
      await H.removeHistory();
      setItems([]);
      toast(t("muziekherkenning.history.cleared"), { kind: "ok" });
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function remove(id: string) {
    try {
      await H.removeHistory(id);
      setItems((now) => (now ?? []).filter((i) => i.id !== id));
    } catch (e) {
      setError(errorText(e));
    }
  }

  return (
    <>
      <section className="mh-listen" aria-labelledby="mh-listen-title">
        <h2 id="mh-listen-title">{t("muziekherkenning.listen.title")}</h2>
        <div className="mh-buttons">
          {busy === "listen" ? (
            <Button
              variant="primary"
              icon="mic"
              className="mh-big on"
              onClick={stop}
            >
              {t("muziekherkenning.listen.stop")}
            </Button>
          ) : (
            <Button
              variant="primary"
              icon="mic"
              className="mh-big"
              busy={busy === "recognize"}
              onClick={() => void listen()}
            >
              {t("muziekherkenning.listen.start")}
            </Button>
          )}
          <Button
            disabled={busy !== null}
            onClick={() => file.current?.click()}
          >
            {t("muziekherkenning.listen.file")}
          </Button>
          <input
            ref={file}
            type="file"
            accept="audio/*,video/*"
            hidden
            onChange={picked}
          />
        </div>
        <p className="muted" aria-live="polite">
          {busy === "listen"
            ? t("muziekherkenning.listen.listening", { n: left })
            : busy === "recognize"
              ? t("muziekherkenning.listen.busy")
              : t("muziekherkenning.listen.hint", { n: H.RECORD_S })}
        </p>
        {!status.audd && (
          <p className="muted mh-note">
            {t("muziekherkenning.listen.weakMic")}
          </p>
        )}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {result && result.matches.length > 0 && (
          <div className="mh-result">
            <p className="muted">
              {result.via === "audd"
                ? t("muziekherkenning.match.via.audd")
                : t("muziekherkenning.match.via.acoustid")}
            </p>
            <ul
              className="mh-matches"
              aria-label={t("muziekherkenning.match.label")}
            >
              {result.matches.map((m, i) => (
                <MatchCard
                  key={`${m.recording_mbid ?? m.title}-${i}`}
                  m={m}
                  big={i === 0}
                  openArtist={openArtist}
                />
              ))}
            </ul>
          </div>
        )}
      </section>
      <section className="mh-history" aria-labelledby="mh-history-title">
        <div className="mh-head">
          <h2 id="mh-history-title">{t("muziekherkenning.history.title")}</h2>
          {items && items.length > 0 && (
            <Button variant="ghost" onClick={() => void clear()}>
              {t("muziekherkenning.history.clear")}
            </Button>
          )}
        </div>
        {items === null ? (
          <Skeleton lines={2} />
        ) : items.length === 0 ? (
          <p className="muted">{t("muziekherkenning.history.empty")}</p>
        ) : (
          <ul className="mh-rows">
            {items.map((i) => (
              <li key={i.id}>
                <Cover release={i.release_mbid} size={40} />
                <div className="mh-info">
                  <strong>{i.title}</strong>
                  <span className="muted">
                    {i.artist}
                    {i.album ? ` · ${i.album}` : ""} ·{" "}
                    {new Date(i.at).toLocaleDateString()}
                  </span>
                </div>
                <span className="toolbar">
                  <Button
                    variant="ghost"
                    onClick={() => navigate(H.youtubeHref(i.title, i.artist))}
                  >
                    {t("muziekherkenning.match.youtube")}
                  </Button>
                  {i.artist_mbid && (
                    <Button
                      variant="ghost"
                      onClick={() => openArtist(i.artist_mbid as string)}
                    >
                      {t("muziekherkenning.match.discover")}
                    </Button>
                  )}
                  <Button variant="ghost" onClick={() => void remove(i.id)}>
                    {t("muziekherkenning.history.remove")}
                  </Button>
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

function MatchCard({
  m,
  big,
  openArtist,
}: {
  m: H.Match;
  big: boolean;
  openArtist(mbid: string): void;
}): JSX.Element {
  const node = m.in_library[0];
  return (
    <li className={big ? "mh-match big" : "mh-match"}>
      <Cover release={m.release_mbid} size={big ? 120 : 56} />
      <div className="mh-info">
        <strong>{m.title}</strong>
        <span>{m.artist}</span>
        <span className="muted">
          {[
            m.album,
            m.year,
            m.bron === "acoustid"
              ? t("muziekherkenning.match.score", {
                  n: Math.round(m.score * 100),
                })
              : null,
          ]
            .filter(Boolean)
            .join(" · ")}
        </span>
        <span className="toolbar">
          {node && (
            <Button
              variant="primary"
              icon="play"
              onClick={() => player.playItems([H.queueItem(node, m)], 0)}
            >
              {t("muziekherkenning.match.play")}
            </Button>
          )}
          <Button onClick={() => navigate(H.youtubeHref(m.title, m.artist))}>
            {t("muziekherkenning.match.youtube")}
          </Button>
          {m.artist_mbid && (
            <Button onClick={() => openArtist(m.artist_mbid as string)}>
              {t("muziekherkenning.match.discover")}
            </Button>
          )}
          {m.link && (
            <a
              className="btn ghost"
              href={m.link}
              target="_blank"
              rel="noopener noreferrer"
            >
              {t("muziekherkenning.match.open")}
            </a>
          )}
        </span>
        {node && (
          <span className="mh-badge">
            {t("muziekherkenning.match.inLibrary")}
          </span>
        )}
      </div>
    </li>
  );
}

/** De voorkant via de server (met het token), of een leeg vlak. */
function Cover({
  release,
  size,
}: {
  release: string | null;
  size: number;
}): JSX.Element {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    if (!release) return;
    const abort = new AbortController();
    let url: string | null = null;
    void H.coverUrl(release, abort.signal).then((u) => {
      if (abort.signal.aborted) {
        if (u) URL.revokeObjectURL(u);
        return;
      }
      url = u;
      setSrc(u);
    });
    return () => {
      abort.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [release]);
  return src ? (
    <img className="mh-cover" src={src} alt="" width={size} height={size} />
  ) : (
    <span
      className="mh-cover empty"
      style={{ width: size, height: size }}
      aria-hidden="true"
    />
  );
}

// --- ontdekken ----------------------------------------------------------------------------------

function ArtistSearch({
  openArtist,
}: {
  openArtist(mbid: string): void;
}): JSX.Element {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<H.ArtistHit[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function search(e: FormEvent) {
    e.preventDefault();
    const query = q.trim();
    if (!query) return;
    setBusy(true);
    try {
      setHits(await H.searchArtists(query));
      setError(null);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="mh-discover" aria-labelledby="mh-discover-title">
      <h2 id="mh-discover-title">{t("muziekherkenning.discover.title")}</h2>
      <form className="toolbar" onSubmit={search} role="search">
        <input
          type="search"
          value={q}
          maxLength={200}
          placeholder={t("muziekherkenning.discover.search")}
          aria-label={t("muziekherkenning.discover.search")}
          onChange={(e) => setQ(e.target.value)}
        />
        <Button type="submit" busy={busy}>
          {t("muziekherkenning.discover.searchButton")}
        </Button>
      </form>
      {error && <p className="error">{error}</p>}
      {hits && hits.length === 0 && (
        <p className="muted">{t("muziekherkenning.discover.noHits")}</p>
      )}
      {hits && hits.length > 0 && (
        <ul className="mh-chips">
          {hits.map((h) => (
            <li key={h.mbid}>
              <Button onClick={() => openArtist(h.mbid)}>
                {h.name}
                {h.detail ? <span className="muted"> ({h.detail})</span> : null}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function ArtistDiscover({
  mbid,
  status,
  onBack,
}: {
  mbid: string;
  status: H.Status;
  onBack(): void;
}): JSX.Element {
  const [view, setView] = useState<H.ArtistView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [, setArtist] = useQueryParam("artiest");

  useEffect(() => {
    H.artist(mbid).then(setView, (e) => setError(errorText(e)));
  }, [mbid]);

  async function radio() {
    if (!view) return;
    setBusy(true);
    try {
      const tracks = await H.radio(mbid, view.artist.name);
      if (!tracks.length) {
        toast(t("muziekherkenning.discover.radioEmpty"));
      } else {
        player.playItems(tracks.map(H.trackItem), 0);
        toast(
          t("muziekherkenning.discover.radioStarted", { n: tracks.length }),
          { kind: "ok" },
        );
      }
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mh">
      <Button variant="link" onClick={onBack}>
        ← {t("muziekherkenning.discover.back")}
      </Button>
      {error && <p className="error">{error}</p>}
      {!view && !error && <Skeleton lines={4} />}
      {view && (
        <>
          <div className="mh-head">
            <h2>{view.artist.name}</h2>
            {view.artist.detail && (
              <span className="muted">{view.artist.detail}</span>
            )}
          </div>
          <span className="toolbar">
            <Button
              variant="primary"
              icon="play"
              busy={busy}
              onClick={() => void radio()}
            >
              {t("muziekherkenning.discover.radio")}
            </Button>
            {view.library_key && (
              <Link to={artistPath(view.library_key)}>
                {t("muziekherkenning.discover.inLibrary")}
              </Link>
            )}
          </span>
          <section aria-labelledby="mh-similar">
            <h3 id="mh-similar">{t("muziekherkenning.discover.similar")}</h3>
            {view.similar.length === 0 ? (
              <p className="muted">
                {t("muziekherkenning.discover.noSimilar")}
              </p>
            ) : (
              <ul className="mh-chips">
                {view.similar.map((s) => (
                  <li key={s.mbid}>
                    <Button
                      className={s.library_key ? "mh-own" : undefined}
                      onClick={() => setArtist(s.mbid)}
                    >
                      {s.name}
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </section>
          <section aria-labelledby="mh-top">
            <h3 id="mh-top">{t("muziekherkenning.discover.top")}</h3>
            {!status.top ? (
              <p className="muted">{t("muziekherkenning.discover.noTop")}</p>
            ) : (
              <ol className="mh-rows">
                {view.top.map((tr, i) => {
                  const node = tr.in_library[0];
                  return (
                    <li key={tr.recording_mbid ?? `${tr.title}-${i}`}>
                      <span className="mh-n">{i + 1}</span>
                      <Cover release={tr.release_mbid} size={40} />
                      <div className="mh-info">
                        <strong>{tr.title}</strong>
                        <span className="muted">
                          {tr.release ? `${tr.release} · ` : ""}
                          {t("muziekherkenning.discover.listens", {
                            n: tr.listens,
                          })}
                        </span>
                      </div>
                      <span className="toolbar">
                        {node ? (
                          <Button
                            icon="play"
                            onClick={() =>
                              player.playItems([H.queueItem(node, tr)], 0)
                            }
                          >
                            {t("muziekherkenning.match.play")}
                          </Button>
                        ) : (
                          <Button
                            variant="ghost"
                            onClick={() =>
                              navigate(H.youtubeHref(tr.title, tr.artist))
                            }
                          >
                            {t("muziekherkenning.match.youtube")}
                          </Button>
                        )}
                      </span>
                    </li>
                  );
                })}
              </ol>
            )}
          </section>
        </>
      )}
    </div>
  );
}
