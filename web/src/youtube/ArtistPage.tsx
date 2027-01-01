// Muziek → YouTube → Artiesten: alles van een artiest op YouTube, van al zijn kanalen samen
// (officieel, Topic en VEVO; de server zoekt ze bij elkaar, api/app/youtube/artist.py). Albums,
// singles, ep's, afspeellijsten en video's hebben elk een tabblad; zoeken en sorteren gaan over wat
// geladen is, en "Meer laden" haalt de volgende bladzijden. Een onderdeel dat niet lukt, zegt dat
// en is opnieuw te proberen. Een hele lijst gaat met één knop naar <map>/<artiest>/<lijst>/, meer
// lijsten tegelijk kan ook. Een geplakte link naar een afspeellijst toont alleen die lijst.
import { type FormEvent, type JSX, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { Tabs, tabPanelProps } from "../ui/Tabs";
import { toast } from "../ui/toast";
import "./artist.css";
import {
  type ArtistData,
  batches,
  canLoad,
  FIRST,
  KINDS,
  type Kind,
  nextWant,
  type PartName,
  partOf,
  type Row,
  rowsOf,
  type Sort,
  sortsFor,
  view,
  type Want,
} from "./model";

const BASE = "/api/v1/youtube";
const PREFIX = "ytartist";
const FOUND = 12;
const FOUND_MAX = 100;

/** Waarmee de pagina opent: een kanaal uit de zoekresultaten, een zoekterm (een naam, @naam of
 * link naar een kanaal) of een link naar een afspeellijst. */
export type Start = { channel: { id: string; title: string } } | { query: string } | { list: string };

interface Artist {
  id: string;
  title: string;
  handle: string | null;
  kind?: "artist" | "channel";
  audience?: number | null;
}

/** GET /lijst?u=…: één afspeellijst uit een geplakte link. */
interface Pasted {
  id: string;
  title: string;
  channel: string;
  channel_id: string | null;
  thumb: string | null;
  count: number;
}

export interface Video {
  id: string;
  title: string;
  channel: string;
  duration: number | null;
}

export default function ArtistPage({
  target,
  sponsor,
  start = null,
  saving,
  onPlay,
  onSave,
  onBack,
}: {
  target: { id: string; name: string } | null;
  sponsor: boolean;
  start?: Start | null;
  /** Wat de pagina van YouTube nu bewaart: "mp3:<id>" of "mp4:<id>" */
  saving: string | null;
  onPlay: (video: Video) => void;
  onSave: (video: Video, kind: "mp3" | "mp4") => void;
  /** Terug naar waar de kanaalnaam aangeklikt is (de zoekresultaten of de abonnementen) */
  onBack?: () => void;
}): JSX.Element {
  const [query, setQuery] = useState(start && "query" in start ? start.query : "");
  const [found, setFound] = useState<{ q: string; n: number; rows: Artist[] } | null>(null);
  const [artist, setArtist] = useState<Artist | null>(null);
  const [data, setData] = useState<ArtistData | null>(null);
  const [pasted, setPasted] = useState<Row | null>(null);
  const [want, setWant] = useState<Want>(FIRST);
  const [tab, setTab] = useState<Kind>("album");
  const [filter, setFilter] = useState("");
  const [sort, setSort] = useState<Sort>("youtube");
  const [chosen, setChosen] = useState<Map<string, Row>>(new Map());
  const [sent, setSent] = useState<Set<string>>(new Set());
  const [as, setAs] = useState<"mp3" | "mp4">("mp3");
  const [busy, setBusy] = useState<string | null>(null);
  // Los van busy: downloaden breekt het verder laden niet af
  const [sending, setSending] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Alleen het antwoord op de laatste vraag telt (eerst kanaal A, dan snel B: A komt niet in B)
  const asked = useRef(0);
  const started = useRef(false);
  const stop = useRef(false);

  async function run(label: string, work: (fresh: () => boolean) => Promise<void>) {
    const n = ++asked.current;
    const fresh = () => asked.current === n;
    setBusy(label);
    setError(null);
    try {
      await work(fresh);
    } catch (e) {
      if (fresh()) setError(errorText(e));
    } finally {
      if (fresh()) setBusy(null);
    }
  }

  function reset(next: Artist | null) {
    setArtist(next);
    setData(null);
    setPasted(null);
    setWant(FIRST);
    setTab("album");
    setFilter("");
    setSort("youtube");
    setChosen(new Map());
  }

  function leave() {
    asked.current++; // een antwoord dat nog onderweg is, telt niet meer
    setBusy(null);
    setError(null);
    reset(null);
  }

  function find(q: string, auto: boolean, n = FOUND) {
    // Een link naar een afspeellijst: die ene lijst (de server kijkt de link na)
    if (/[?&]list=/.test(q)) {
      openList(q);
      return;
    }
    let pick: Artist | undefined;
    void run("search", async (fresh) => {
      reset(null);
      const rows = await api.request<Artist[]>("GET", `${BASE}/artiesten?q=${encodeURIComponent(q)}&n=${n}`);
      if (!fresh()) return;
      setFound({ q, n, rows });
      if (!auto) return;
      // Een kanaalnaam zonder id: het kanaal met precies die naam, liever dan een naamgenoot
      const same = rows.filter((a) => a.title.toLowerCase() === q.toLowerCase());
      pick = same.find((a) => a.kind !== "artist") ?? same[0] ?? (rows.length === 1 ? rows[0] : undefined);
    }).then(() => {
      if (pick) open(pick);
    });
  }

  function search(e: FormEvent) {
    e.preventDefault();
    const q = query.trim();
    // Een link of @naam geeft één kanaal: meteen openen
    if (q) find(q, q.startsWith("@") || q.includes("/"));
  }

  function fetchPage(id: string, w: Want): Promise<ArtistData> {
    const params = `releases=${w.releases}&playlists=${w.playlists}&videos=${w.videos}`;
    return api.request<ArtistData>("GET", `${BASE}/artiesten/${id}?${params}`);
  }

  function open(a: Artist) {
    reset(a);
    void run("open", async (fresh) => {
      const got = await fetchPage(a.id, FIRST);
      if (!fresh()) return;
      setData(got);
      setArtist({ ...a, title: got.title || a.title, handle: got.handle });
      // Het eerste tabblad met iets erin
      setTab(KINDS.find((k) => rowsOf(got, k).length > 0) ?? (got.videos === null ? "video" : "album"));
    });
  }

  /** Meer van één onderdeel (of hetzelfde opnieuw, met extra 0); all gaat door tot het op is. */
  function load(part: PartName, extra: number, all = false) {
    if (!artist || !data) return;
    const id = artist.id;
    stop.current = false;
    void run(`${all ? "all" : "more"}:${part}`, async (fresh) => {
      let now = data;
      let w = want;
      do {
        w = nextWant(now, w, part, extra);
        now = await fetchPage(id, w);
        if (!fresh()) return;
        setData(now);
        setWant(w);
      } while (all && !stop.current && canLoad(now[part]) && !now[part]?.error);
    });
  }

  // Video's haalt de pagina pas op als iemand ze opent
  useEffect(() => {
    if (tab === "video" && data?.videos === null && !busy && !error) load("videos", 1);
  });

  function openList(u: string) {
    reset(null);
    void run("list", async (fresh) => {
      const got = await api.request<Pasted>("GET", `${BASE}/lijst?u=${encodeURIComponent(u)}`);
      if (!fresh()) return;
      setArtist({ id: got.channel_id ?? "", title: got.channel || "YouTube", handle: null });
      setPasted({ id: got.id, title: got.title, count: got.count, thumb: got.thumb });
    });
  }

  useEffect(() => {
    // Eén keer bij het openen; een ander kanaal geeft een nieuwe pagina (key in YouTubePanel)
    if (started.current || !start) return;
    started.current = true;
    if ("channel" in start) open({ ...start.channel, handle: null });
    else if ("list" in start) openList(start.list);
    else find(start.query, true);
  });

  function toggle(row: Row, on: boolean) {
    setChosen((old) => {
      const next = new Map(old);
      if (on) next.set(row.id, row);
      else next.delete(row.id);
      return next;
    });
  }

  async function download(picked: Row[], label: string) {
    if (!artist || !target || !picked.length) return;
    const who = artist.title;
    setSending(label);
    try {
      for (const rows of batches(picked)) {
        await api.request("POST", `${BASE}/artiesten/download`, {
          artist: who,
          lists: rows.map((l) => ({ id: l.id, title: l.title })),
          folder: target.id,
          kind: as,
          sponsor,
        });
        setSent((old) => new Set([...old, ...rows.map((l) => l.id)]));
      }
      setChosen(new Map());
      setError(null);
      toast(t("ytartiest.queued", { n: picked.length, folder: `${target.name}/${who}` }), { kind: "ok" });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setSending(null);
    }
  }

  function thumb(src: string | null | undefined, icon: "album" | "list"): JSX.Element {
    return src ? (
      <img src={src} alt="" loading="lazy" width={160} height={90} />
    ) : (
      <span className="youtube-thumb" aria-hidden="true">
        <Icon name={icon} size={32} />
      </span>
    );
  }

  function listRow(l: Row): JSX.Element {
    const done = sent.has(l.id);
    const meta = [
      t(`ytartiest.kind.${l.kind ?? "playlist"}`),
      l.year ? String(l.year) : "",
      l.count != null ? t("ytartiest.count", { n: l.count }) : "",
      l.explicit ? t("ytartiest.explicit") : "",
      data && data.channels.length > 1 ? (l.channel ?? "") : "",
    ];
    return (
      <li key={l.id}>
        {thumb(l.thumb, l.kind ? "album" : "list")}
        <div className="youtube-info">
          <strong>{l.title}</strong>
          <span className="muted">{meta.filter(Boolean).join(" · ")}</span>
          <span className="toolbar">
            <Button
              icon={done ? "check" : "download"}
              disabled={!target || done}
              busy={sending === `one:${l.id}`}
              aria-label={done ? undefined : t("ytartiest.downloadList", { title: l.title })}
              onClick={() => void download([l], `one:${l.id}`)}
            >
              {done ? t("ytartiest.sent") : t("ytartiest.downloadShort")}
            </Button>
            {!pasted && (
              <label className="checkbox">
                <input
                  type="checkbox"
                  checked={chosen.has(l.id)}
                  aria-label={t("ytartiest.pick", { title: l.title })}
                  onChange={(e) => toggle(l, e.target.checked)}
                />
                {t("ytartiest.pickShort")}
              </label>
            )}
          </span>
        </div>
      </li>
    );
  }

  function videoRow(r: Row): JSX.Element {
    const video: Video = { id: r.id, title: r.title, channel: r.channel ?? "", duration: r.duration ?? null };
    return (
      <li key={r.id}>
        {thumb(r.thumb ?? `https://i.ytimg.com/vi/${r.id}/mqdefault.jpg`, "list")}
        <div className="youtube-info">
          <strong>{r.title}</strong>
          <span className="muted">
            {[r.duration ? fmt.duration(r.duration) : "", video.channel].filter(Boolean).join(" · ")}
          </span>
          <span className="toolbar">
            <Button aria-label={t("ytartiest.playVideo", { title: r.title })} onClick={() => onPlay(video)}>
              {t("ytartiest.play")}
            </Button>
            {(["mp3", "mp4"] as const).map((k) => (
              <Button
                key={k}
                icon="download"
                disabled={!target}
                busy={saving === `${k}:${r.id}`}
                aria-label={t("ytartiest.saveVideo", { title: r.title, kind: k })}
                onClick={() => onSave(video, k)}
              >
                {t(k === "mp3" ? "ytartiest.audio" : "ytartiest.video")}
              </Button>
            ))}
          </span>
        </div>
      </li>
    );
  }

  /** Bewaren als, en wat er met de gekozen lijsten kan. */
  function downloads(shown: Row[]): JSX.Element {
    return (
      <div className="music-toolbar">
        <label>
          <span>{t("ytartiest.as")}</span>
          <select value={as} onChange={(e) => setAs(e.target.value as "mp3" | "mp4")}>
            <option value="mp3">{t("ytartiest.audio")}</option>
            <option value="mp4">{t("ytartiest.video")}</option>
          </select>
        </label>
        {shown.length > 1 && (
          <Button onClick={() => setChosen((old) => new Map([...old, ...shown.map((l) => [l.id, l] as const)]))}>
            {t("ytartiest.all")}
          </Button>
        )}
        {chosen.size > 0 && (
          <>
            <Button onClick={() => setChosen(new Map())}>{t("ytartiest.clear")}</Button>
            <Button
              variant="primary"
              icon="download"
              disabled={!target}
              busy={sending === "download"}
              onClick={() => void download([...chosen.values()], "download")}
            >
              {t("ytartiest.download", { n: chosen.size, folder: target ? `${target.name}/${artist?.title}` : "" })}
            </Button>
          </>
        )}
      </div>
    );
  }

  function content(page: ArtistData): JSX.Element {
    const part = partOf(tab);
    const info = page[part];
    const all = rowsOf(page, tab);
    const shown = view(all, filter, sort);
    const working = busy === `more:${part}` || busy === `all:${part}`;
    // Een leeg soort blijft weg, tenzij er nog iets kan komen of het ophalen mislukte
    const kinds = KINDS.filter((k) => {
      const p = page[partOf(k)];
      return k === tab || p === null || rowsOf(page, k).length > 0 || p.error !== null;
    });
    return (
      <>
        {page.channels.length > 1 && (
          <p className="muted">{t("ytartiest.from", { channels: page.channels.map((c) => c.title).join(", ") })}</p>
        )}
        {page.incomplete && (
          <p role="status">
            {t("ytartiest.incomplete")}{" "}
            <Button busy={busy === "more:releases"} onClick={() => load("releases", 0)}>
              {t("ytartiest.retry")}
            </Button>
          </p>
        )}
        <Tabs
          label={t("ytartiest.kinds")}
          idPrefix={PREFIX}
          current={tab}
          onSelect={(id) => {
            const next = id as Kind;
            setTab(next);
            if (!sortsFor(next).includes(sort)) setSort("youtube");
          }}
          tabs={kinds.map((k) => {
            const p = page[partOf(k)];
            const n = view(rowsOf(page, k), filter, "youtube").length;
            return { id: k, label: t(`ytartiest.tab.${k}`), badge: p ? `${fmt.number(n)}${p.more ? "+" : ""}` : undefined };
          })}
        />
        <section {...tabPanelProps(PREFIX, tab)} className="ytartist">
          <div className="music-toolbar" role="search">
            <label>
              <span>{t("ytartiest.filter")}</span>
              <input type="search" value={filter} maxLength={200} onChange={(e) => setFilter(e.target.value)} />
            </label>
            <label>
              <span>{t("ytartiest.sort")}</span>
              <select value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
                {sortsFor(tab).map((s) => (
                  <option key={s} value={s}>
                    {t(`ytartiest.sorts.${s}`)}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {tab !== "video" && (all.length > 0 || chosen.size > 0) && downloads(shown)}
          {info?.error && (
            <p className="field-error" role="alert">
              {t("ytartiest.partFailed", { reason: info.error })}{" "}
              <Button busy={working} onClick={() => load(part, 1)}>
                {t("ytartiest.retry")}
              </Button>
            </p>
          )}
          {info && canLoad(info) && (filter || sort !== "youtube") && <p className="muted">{t("ytartiest.partial")}</p>}
          {!info && working && <p className="muted">{t("ytartiest.loading")}</p>}
          {!info && error && <Button onClick={() => load(part, 1)}>{t("ytartiest.retry")}</Button>}
          {info && !shown.length && !info.error && !working && (
            <p className="muted">{all.length ? t("ytartiest.noMatch") : t(`ytartiest.empty.${tab}`)}</p>
          )}
          {shown.length > 0 && (
            <ul className="youtube-results" aria-label={t(`ytartiest.tab.${tab}`)}>
              {shown.map(tab === "video" ? videoRow : listRow)}
            </ul>
          )}
          {canLoad(info) && !info?.error && (
            <div className="music-toolbar">
              <Button busy={busy === `more:${part}`} disabled={busy !== null} onClick={() => load(part, 1)}>
                {t("ytartiest.more")}
              </Button>
              {busy === `all:${part}` ? (
                <Button
                  onClick={() => {
                    stop.current = true;
                  }}
                >
                  {t("ytartiest.stop")}
                </Button>
              ) : (
                <Button disabled={busy !== null} onClick={() => load(part, 5, true)}>
                  {t("ytartiest.everything")}
                </Button>
              )}
            </div>
          )}
        </section>
      </>
    );
  }

  return (
    <section aria-labelledby="youtube-artists" className="youtube-artists">
      {onBack && (
        <Button variant="link" icon="chevron-left" onClick={onBack}>
          {t("ytartiest.back")}
        </Button>
      )}
      <h2 id="youtube-artists">{artist ? artist.title : t("ytartiest.title")}</h2>
      {!artist && (
        <>
          <p className="muted">{t("ytartiest.intro")}</p>
          <form className="music-toolbar" onSubmit={search} role="search">
            <label>
              <span>{t("ytartiest.search")}</span>
              <input
                type="search"
                value={query}
                maxLength={500}
                placeholder={t("ytartiest.placeholder")}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
            <Button type="submit" variant="primary" busy={busy === "search" || busy === "list"}>
              {t("ytartiest.go")}
            </Button>
          </form>
        </>
      )}
      {artist && (
        <div className="music-toolbar">
          {artist.handle && <span className="muted">{artist.handle}</span>}
          <Button onClick={leave}>{t("ytartiest.change")}</Button>
          {pasted && artist.id && (
            <Button variant="link" onClick={() => open(artist)}>
              {t("ytartiest.whole", { name: artist.title })}
            </Button>
          )}
          {!data && !pasted && error && <Button onClick={() => open(artist)}>{t("ytartiest.retry")}</Button>}
        </div>
      )}
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      {busy === "open" && <p className="muted">{t("ytartiest.loading")}</p>}
      {busy === "list" && <p className="muted">{t("ytartiest.listLoading")}</p>}
      {!artist && found && !found.rows.length && <p className="muted">{t("ytartiest.none")}</p>}
      {!artist && found && found.rows.length > 0 && (
        <>
          <ul className="youtube-found" aria-label={t("ytartiest.found")}>
            {found.rows.map((a) => (
              <li key={a.id}>
                <Button variant="link" onClick={() => open(a)}>
                  {a.title}
                </Button>
                <span className="muted">
                  {" "}
                  {[
                    a.kind ? t(a.kind === "artist" ? "ytartiest.isArtist" : "ytartiest.isChannel") : "",
                    a.audience ? t("ytartiest.audience", { n: fmt.number(a.audience, { notation: "compact" }) }) : "",
                    a.handle ?? "",
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </li>
            ))}
          </ul>
          {found.rows.length >= found.n && found.n < FOUND_MAX && (
            <Button busy={busy === "search"} onClick={() => find(found.q, false, Math.min(FOUND_MAX, found.n + 30))}>
              {t("ytartiest.moreArtists")}
            </Button>
          )}
        </>
      )}
      {artist && pasted && (
        <div className="ytartist">
          {downloads([])}
          {!target && <p className="muted">{t("ytartiest.noTarget")}</p>}
          <ul className="youtube-results">{listRow(pasted)}</ul>
        </div>
      )}
      {artist && data && (
        <div className="ytartist">
          {!target && <p className="muted">{t("ytartiest.noTarget")}</p>}
          {content(data)}
        </div>
      )}
    </section>
  );
}
