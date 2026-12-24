// /downloader (plugin downloader, docs/downloader.md): alles downloaden, de pyLoad-vervanger.
// Links plakken (of een linklijst openen), kiezen waar het komt (een map in Bestanden of de eigen
// pc), met vinkjes voor ClamAV en uitpakken; daaronder de pakketten met hun downloads.
// Een eigen chunk: alleen als de plugin aan staat (menu-item), anders nooit geladen.

import { type ChangeEvent, type FormEvent, type JSX, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { FolderPicker } from "../FolderPicker";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import {
  API,
  busy,
  type Caps,
  type ClickNLoad,
  clickNLoad,
  errorKey,
  findLinks,
  type Item,
  newlyReady,
  type Overview,
  type Package,
  passwordList,
  pct,
  waits,
} from "./util";
import "./downloader.css";

const FAST_MS = 2000;
const SLOW_MS = 15000;

async function saveToPc(item: Item): Promise<void> {
  const { url } = await api.request<{ url: string }>("POST", `${API}/items/${item.id}/link`);
  const a = document.createElement("a");
  a.href = url;
  a.download = item.name;
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

export default function DownloaderPage(): JSX.Element {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Van een Click'n'Load-knop op een website: het formulier staat dan al ingevuld klaar
  const [given, setGiven] = useState<ClickNLoad | null>(() => clickNLoad(window.location.hash));
  const [adding, setAdding] = useState(given !== null);
  // Downloads voor de pc die op deze pagina nog liepen: komen ze klaar, dan haalt de browser
  // ze meteen op
  const watching = useRef(new Set<string>());

  const reload = useCallback(async () => {
    try {
      const next = await api.request<Overview>("GET", API);
      for (const id of newlyReady(next.packages, watching.current)) {
        watching.current.delete(id);
        const item = next.packages.flatMap((p) => p.items).find((i) => i.id === id);
        if (item) saveToPc(item).catch(() => undefined);
      }
      for (const p of next.packages) {
        if (p.target !== "pc") continue;
        for (const i of p.items) if (i.state === "queued" || i.state === "active") watching.current.add(i.id);
      }
      setData(next);
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);
  useEffect(() => {
    // Weg uit de adresbalk en de geschiedenis: er kan een wachtwoord in staan
    if (given) window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
  }, [given]);
  const fast = data ? busy(data.packages) : false;
  useEffect(() => {
    // Hidden: only while a download for this computer runs, because the page has to fetch it
    const tick = () => {
      if (!document.hidden || watching.current.size > 0) void reload();
    };
    const timer = setInterval(tick, fast ? FAST_MS : SLOW_MS);
    document.addEventListener("visibilitychange", tick);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [fast, reload]);

  async function act(path: string, method = "POST") {
    try {
      await api.request(method, `${API}${path}`);
    } catch (e) {
      setError(errorText(e));
    }
    await reload();
  }

  const finished = data?.packages.some(
    (p) => p.items.length > 0 && p.items.every((i) => ["done", "failed", "infected"].includes(i.state)),
  );

  return (
    <main className="wide downloader">
      <PageTitle>{t("downloader.title")}</PageTitle>
      <p className="muted">{t("downloader.intro")}</p>
      <p className="row">
        {!adding && (
          <Button variant="primary" icon="download" onClick={() => setAdding(true)}>
            {t("downloader.add")}
          </Button>
        )}{" "}
        {finished && <Button onClick={() => void act("/klaar-wissen")}>{t("downloader.clearDone")}</Button>}
      </p>
      {adding && data && (
        <AddForm
          caps={data.caps}
          given={given}
          onCancel={() => {
            setAdding(false);
            setGiven(null);
          }}
          onAdded={(pkg) => {
            setAdding(false);
            setGiven(null);
            if (pkg.target === "pc") for (const i of pkg.items) watching.current.add(i.id);
            void reload();
          }}
        />
      )}
      {error && <p role="alert">{error}</p>}
      {!data && !error && <Spinner />}
      {data?.packages.length === 0 && !adding && (
        <EmptyState icon="download" title={t("downloader.none")}>
          <p>{t("downloader.noneText")}</p>
        </EmptyState>
      )}
      {data?.packages.map((p) => (
        <PackageCard key={p.id} pkg={p} caps={data.caps} act={act} onError={setError} />
      ))}
      <details className="downloader-cnl">
        <summary>{t("downloader.cnl.title")}</summary>
        <p>{t("downloader.cnl.text")}</p>
        <p>
          <a className="btn" href={`${API}/click-n-load.user.js`} target="_blank" rel="noopener">
            {t("downloader.cnl.install")}
          </a>
        </p>
      </details>
    </main>
  );
}

function AddForm({
  caps,
  given,
  onCancel,
  onAdded,
}: {
  caps: Caps;
  given: ClickNLoad | null;
  onCancel: () => void;
  onAdded: (pkg: Package) => void;
}): JSX.Element {
  const [text, setText] = useState(given?.urls ?? "");
  const [name, setName] = useState((given?.package ?? "").slice(0, 200));
  const [passwords, setPasswords] = useState(given?.passwords ?? "");
  const [target, setTarget] = useState<"cloud" | "pc">("cloud");
  const [folder, setFolder] = useState<{ id: string; name: string } | null>(null);
  const [choosing, setChoosing] = useState(false);
  const [scan, setScan] = useState(caps.scan);
  const [extract, setExtract] = useState(caps.extract && Boolean(given?.passwords));
  const [videoMode, setVideoMode] = useState<"video" | "audio">("video");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { crypted, jk } = given ?? {};
  useEffect(() => {
    if (!crypted || !jk) return;
    api.request<{ links: string[] }>("POST", `${API}/cnl`, { crypted, jk }).then(
      (r) => setText((old) => (old.trim() ? `${old.trim()}\n` : "") + r.links.join("\n")),
      (e: unknown) => setError(errorText(e)),
    );
  }, [crypted, jk]);
  const found = findLinks(text);
  const hasVideo = found.some((u) => /youtu|vimeo|dailymotion|twitch|tiktok|instagram|facebook|soundcloud/i.test(u));
  const hasTorrent = found.some((u) => /^(?:magnet:|.*\.torrent(?:\?|$))/i.test(u));

  async function readFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const body = await file.text();
    setText((old) => (old.trim() ? `${old.trim()}\n${body}` : body));
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (target === "cloud" && !folder) {
      setError(t("downloader.needFolder"));
      return;
    }
    setSending(true);
    setError(null);
    try {
      const pkg = await api.request<Package>("POST", `${API}/pakketten`, {
        links: text,
        name,
        target,
        folder_id: target === "cloud" ? folder?.id : null,
        scan,
        extract,
        passwords: extract && target === "cloud" ? passwordList(passwords) : [],
        video_mode: videoMode,
      });
      onAdded(pkg);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSending(false);
    }
  }

  return (
    <form className="downloader-form" onSubmit={submit}>
      <Field
        label={t("downloader.links")}
        hint={found.length ? t("downloader.found", { n: found.length }) : t("downloader.linksHint")}
      >
        {(c) => (
          <textarea
            {...c}
            value={text}
            onChange={(e) => setText(e.target.value)}
            spellCheck={false}
            autoFocus
          />
        )}
      </Field>
      <p>
        <label className="btn">
          {t("downloader.linksFile")}
          <input type="file" accept=".txt,text/plain" hidden onChange={(e) => void readFile(e)} />
        </label>
      </p>
      {hasVideo && !caps.video && <p className="muted">{t("downloader.noVideo")}</p>}
      {hasTorrent && (!caps.torrent || target === "pc") && <p className="muted">{t("downloader.noTorrent")}</p>}
      <Field label={t("downloader.name")}>
        {(c) => <input {...c} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />}
      </Field>
      <fieldset>
        <legend>{t("downloader.where")}</legend>
        <label className="check">
          <input type="radio" checked={target === "cloud"} onChange={() => setTarget("cloud")} />{" "}
          {t("downloader.toCloud")}
        </label>
        {target === "cloud" && (
          <p>
            {folder ? t("downloader.folder", { name: folder.name || "/" }) : t("downloader.noFolder")}{" "}
            <Button onClick={() => setChoosing(true)}>{t("downloader.chooseFolder")}</Button>
          </p>
        )}
        <label className="check">
          <input type="radio" checked={target === "pc"} onChange={() => setTarget("pc")} /> {t("downloader.toPc")}
        </label>
        {target === "pc" && <p className="muted">{t("downloader.toPcHint", { days: caps.keep_days })}</p>}
      </fieldset>
      <fieldset>
        <label className="check">
          <input type="checkbox" checked={scan} disabled={!caps.scan} onChange={(e) => setScan(e.target.checked)} />{" "}
          {caps.scan ? t("downloader.scan") : t("downloader.scanOff")}
        </label>
        {caps.scan && scan && <small className="muted">{t("downloader.scanHint")}</small>}
        {target === "cloud" && (
          <label className="check">
            <input
              type="checkbox"
              checked={extract}
              disabled={!caps.extract}
              onChange={(e) => setExtract(e.target.checked)}
            />{" "}
            {caps.extract ? t("downloader.extract") : t("downloader.extractOff")}
          </label>
        )}
        {target === "cloud" && extract && (
          <Field label={t("downloader.passwords")} hint={t("downloader.passwordsHint")}>
            {(c) => (
              <textarea
                {...c}
                className="downloader-passwords"
                value={passwords}
                onChange={(e) => setPasswords(e.target.value)}
                spellCheck={false}
                autoCapitalize="off"
              />
            )}
          </Field>
        )}
      </fieldset>
      {caps.video && (
        <fieldset>
          <legend>{t("downloader.videoMode")}</legend>
          <label className="check">
            <input type="radio" checked={videoMode === "video"} onChange={() => setVideoMode("video")} />{" "}
            {t("downloader.videoWhole")}
          </label>
          <label className="check">
            <input type="radio" checked={videoMode === "audio"} onChange={() => setVideoMode("audio")} />{" "}
            {t("downloader.videoAudio")}
          </label>
        </fieldset>
      )}
      {error && <p role="alert">{error}</p>}
      <p className="row">
        <Button type="submit" variant="primary" busy={sending} disabled={!found.length}>
          {t("downloader.start")}
        </Button>{" "}
        <Button onClick={onCancel}>{t("downloader.cancel")}</Button>
      </p>
      {choosing && (
        <FolderPicker
          title={t("downloader.pickTitle")}
          action={t("downloader.chooseHere")}
          startId={folder?.id ?? null}
          check={(f) => (f.permission === "read" ? t("downloader.notWritable") : null)}
          onPick={(id, f) => {
            setFolder({ id, name: f.name });
            setChoosing(false);
          }}
          onClose={() => setChoosing(false)}
        />
      )}
    </form>
  );
}

function reason(code: string): string {
  const k = errorKey(code);
  if ("text" in k) return k.text;
  const base = t(k.key, k.vars);
  return k.detail ? `${base}: ${k.detail}` : base;
}

function PackageCard({
  pkg,
  caps,
  act,
  onError,
}: {
  pkg: Package;
  caps: Caps;
  act: (path: string, method?: string) => Promise<void>;
  onError: (text: string) => void;
}): JSX.Element {
  const waiting = waits(pkg, caps);
  const running = pkg.items.some((i) => (i.state === "queued" || i.state === "active") && i.kind !== "torrent");
  const stopped = pkg.items.some((i) => i.state === "paused" || i.state === "failed");
  const where =
    pkg.target === "pc"
      ? t("downloader.toPcShort")
      : pkg.folder_name !== null
        ? t("downloader.toFolder", { name: pkg.folder_name || "/" })
        : t("downloader.toFolderGone");

  async function remove() {
    const ok = await confirm({
      title: t("downloader.removeTitle", { name: pkg.name }),
      message: t("downloader.removeText"),
      confirm: t("downloader.remove"),
      danger: true,
    });
    if (ok) await act(`/pakketten/${pkg.id}`, "DELETE");
  }

  return (
    <section className="downloader-package">
      <header>
        <div>
          <h2>{pkg.name}</h2>
          <span className="muted">
            {pkg.target === "cloud" && pkg.folder_id && pkg.folder_name !== null ? (
              <Link to={`/map/${pkg.folder_id}`}>{where}</Link>
            ) : (
              where
            )}
            {pkg.scan && ` · ${t("downloader.scanned")}`}
            {waiting && caps.hours && ` · ${t("downloader.waits", { from: caps.hours[0] })}`}
          </span>
        </div>
        <div className="downloader-actions">
          {waiting && (
            <Button icon="play" onClick={() => void act(`/pakketten/${pkg.id}/nu`)}>
              {t("downloader.startNow")}
            </Button>
          )}
          {running && (
            <Button icon="pause" onClick={() => void act(`/pakketten/${pkg.id}/pauze`)}>
              {t("downloader.pauseAll")}
            </Button>
          )}
          {stopped && (
            <Button icon="play" onClick={() => void act(`/pakketten/${pkg.id}/hervat`)}>
              {t("downloader.resumeAll")}
            </Button>
          )}
          <Button variant="ghost" icon="trash" onClick={() => void remove()}>
            {t("downloader.remove")}
          </Button>
        </div>
      </header>
      <ul className="downloader-items">
        {pkg.items.map((i) => (
          <ItemRow key={i.id} item={i} pkg={pkg} act={act} onError={onError} />
        ))}
      </ul>
    </section>
  );
}

function ItemRow({
  item: i,
  pkg,
  act,
  onError,
}: {
  item: Item;
  pkg: Package;
  act: (path: string, method?: string) => Promise<void>;
  onError: (text: string) => void;
}): JSX.Element {
  const p = pct(i);
  const meta: string[] = [t(`downloader.kind.${i.kind}`), t(`downloader.state.${i.state}`)];
  if (i.state === "active" || i.state === "paused" || i.state === "queued") {
    if (i.size) meta.push(t("downloader.progress", { done: fmt.bytes(i.done_bytes), size: fmt.bytes(i.size) }));
    else if (i.done_bytes) meta.push(fmt.bytes(i.done_bytes));
    if (i.state === "active" && i.speed > 0) meta.push(t("downloader.speed", { speed: fmt.bytes(i.speed) }));
    if (i.state === "active" && i.parts > 1) meta.push(t("downloader.parts", { n: i.parts }));
    if (i.state === "queued" && i.attempts > 0) meta.push(t("downloader.retrying", { n: i.attempts + 1 }));
  } else if (i.state === "done" && i.size) {
    meta.push(fmt.bytes(i.size));
  }
  const bad = i.state === "failed" || i.state === "infected";
  const torrent = i.kind === "torrent";
  return (
    <li>
      <div>
        <div className="downloader-name" title={i.url}>
          {i.name}
        </div>
        <div className="downloader-meta muted">{meta.join(" · ")}</div>
        {(i.state === "active" || i.state === "paused") && (
          <progress max={100} value={p ?? undefined} aria-label={i.name} />
        )}
        {i.virus && <div className="downloader-meta downloader-bad">{t("downloader.virus", { name: i.virus })}</div>}
        {i.error && !(i.state === "queued" && i.attempts > 0) && (
          <div className={`downloader-meta ${bad ? "downloader-bad" : "muted"}`}>{reason(i.error)}</div>
        )}
      </div>
      <div className="downloader-actions">
        {!torrent && (i.state === "queued" || i.state === "active") && (
          <Button variant="ghost" icon="pause" aria-label={t("downloader.pause")} onClick={() => void act(`/items/${i.id}/pauze`)} />
        )}
        {!torrent && i.state === "paused" && (
          <Button variant="ghost" icon="play" onClick={() => void act(`/items/${i.id}/hervat`)}>
            {t("downloader.resume")}
          </Button>
        )}
        {!torrent && i.state === "failed" && (
          <Button variant="ghost" onClick={() => void act(`/items/${i.id}/hervat`)}>
            {t("downloader.retry")}
          </Button>
        )}
        {i.state === "done" && i.file && (
          <Button variant="primary" icon="download" onClick={() => saveToPc(i).catch((e) => onError(errorText(e)))}>
            {t("downloader.save")}
          </Button>
        )}
        {i.state === "done" && pkg.target === "cloud" && pkg.folder_id && !torrent && (
          <Link className="btn ghost" to={`/map/${pkg.folder_id}`}>
            {t("downloader.open")}
          </Link>
        )}
        {torrent && i.torrent_id && (
          <Link className="btn ghost" to="/media/torrents">
            {t("downloader.torrents")}
          </Link>
        )}
        <Button
          variant="ghost"
          icon="close"
          aria-label={t("downloader.remove")}
          onClick={() =>
            void confirm({ title: t("downloader.removeItemTitle"), confirm: t("downloader.remove"), danger: true }).then(
              (ok) => (ok ? act(`/items/${i.id}`, "DELETE") : undefined),
            )
          }
        />
      </div>
    </li>
  );
}
