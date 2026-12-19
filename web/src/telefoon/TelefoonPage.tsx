// /telefoon (plugin telefoon, Jonas 18-12 "zoals KDE Connect"): je gekoppelde telefoons. Per
// telefoon: de stand, de telefoon bedienen (rinkelen, muziek, volume, klembord, link openen),
// bestanden via de cloud heen en weer, en zijn meldingen. Daaronder de afstandsbediening voor wat
// er in een ander tabblad of een app speelt, met Verder kijken en albums om af te spelen.
// Live via de gebeurtenissen "telefoon" en "telefoon_spelers".
import { type ChangeEvent, type FormEvent, type JSX, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useReloadOn } from "../events";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { getHome, listAlbums, listLibraries } from "../media/api";
import type { AlbumCard, Card } from "../media/types";
import { useQueryParam } from "../router";
import { Button, IconButton } from "../ui/Button";
import { confirm, prompt } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { MenuButton } from "../ui/Menu";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { uploadFile } from "../upload";
import {
  type CommandIn,
  control,
  type ControlIn,
  getFolder,
  getNotes,
  getOverview,
  type Overview,
  type Phone,
  type PhoneNote,
  type Player,
  removePhone,
  renamePhone,
  sendCommand,
  sendFile,
} from "./api";
import { setPref, TAB_SID, usePref } from "./prefs";
import "./telefoon.css";

function networkText(value: string): string {
  if (value === "wifi" || value === "mobile" || value === "ethernet" || value === "none") {
    return t(`telefoon.network.${value}`);
  }
  return value;
}

/** 83 → "1:23", 4000 → "1:06:40" */
export function clock(s: number | null): string {
  if (s === null || !Number.isFinite(s)) return "–";
  const total = Math.max(0, Math.floor(s));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const sec = String(total % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
}

function statusText(p: Phone): string {
  if (!p.enabled) return t("telefoon.reach.off");
  if (p.online) return t("telefoon.reach.online");
  return p.last_seen_at ? t("telefoon.reach.seen", { when: fmt.relative(p.last_seen_at) }) : t("telefoon.reach.never");
}

// --- De telefoon bedienen ------------------------------------------------------------------------

function PhoneControls({ phone }: { phone: Phone }): JSX.Element {
  const [busy, setBusy] = useState<string | null>(null);
  const [clip, setClip] = useState("");
  const [url, setUrl] = useState("");
  const off = !phone.enabled || !phone.online;

  const run = async (id: string, body: CommandIn, done?: string) => {
    setBusy(id);
    try {
      await sendCommand(phone.id, body);
      if (done) toast(done, { kind: "ok" });
      return true;
    } catch (e) {
      toast(errorText(e), { kind: "error" });
      return false;
    } finally {
      setBusy(null);
    }
  };

  const ring = async () => {
    const text = await prompt({
      title: t("telefoon.control.ringTitle"),
      label: t("telefoon.control.ringLabel"),
      initial: "",
      confirm: t("telefoon.control.ring"),
    });
    if (text === null) return;
    await run("ring", { kind: "ring", text }, t("telefoon.control.ringing"));
  };

  return (
    <section className="tf-block" aria-labelledby="tf-control">
      <h3 id="tf-control">{t("telefoon.control.title")}</h3>
      {off && <p className="tf-hint">{t(phone.enabled ? "telefoon.control.offline" : "telefoon.control.unlinked")}</p>}
      <div className="tf-row">
        <Button icon="bell" busy={busy === "ring"} disabled={off} onClick={() => void ring()}>
          {t("telefoon.control.ring")}
        </Button>
        <Button disabled={off} busy={busy === "stop"} onClick={() => void run("stop", { kind: "stop" })}>
          {t("telefoon.control.stop")}
        </Button>
      </div>
      <div className="tf-media" aria-label={t("telefoon.control.mediaLabel")} role="group">
        <p className="tf-now">
          {phone.media ? (
            <>
              <strong>{phone.media.title || phone.media.app}</strong>
              {phone.media.artist && <span> · {phone.media.artist}</span>}
              {phone.media.app && phone.media.title && <span className="tf-muted"> ({phone.media.app})</span>}
            </>
          ) : (
            <span className="tf-muted">{t("telefoon.control.nothing")}</span>
          )}
        </p>
        <div className="tf-row">
          <IconButton
            icon="chevron-left"
            label={t("telefoon.control.previous")}
            disabled={off}
            onClick={() => void run("prev", { kind: "media", action: "previous" })}
          />
          <IconButton
            icon={phone.media?.playing ? "pause" : "play"}
            label={phone.media?.playing ? t("telefoon.control.pause") : t("telefoon.control.play")}
            disabled={off}
            onClick={() => void run("pp", { kind: "media", action: "play_pause" })}
          />
          <IconButton
            icon="chevron-right"
            label={t("telefoon.control.next")}
            disabled={off}
            onClick={() => void run("next", { kind: "media", action: "next" })}
          />
          <span className="tf-sep" />
          <Button disabled={off} onClick={() => void run("vd", { kind: "volume", action: "down" })}>
            {t("telefoon.control.volumeDown")}
          </Button>
          <Button disabled={off} onClick={() => void run("vu", { kind: "volume", action: "up" })}>
            {t("telefoon.control.volumeUp")}
          </Button>
          <Button disabled={off} onClick={() => void run("vm", { kind: "volume", action: "mute" })}>
            {t("telefoon.control.mute")}
          </Button>
        </div>
      </div>
      <form
        className="tf-inline"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          if (clip.trim())
            void run("clip", { kind: "clipboard", text: clip }, t("telefoon.control.clipboardSent")).then(
              (ok) => ok && setClip(""),
            );
        }}
      >
        <label htmlFor="tf-clip">{t("telefoon.control.clipboard")}</label>
        <input id="tf-clip" value={clip} maxLength={4000} onChange={(e) => setClip(e.target.value)} />
        <Button type="submit" busy={busy === "clip"} disabled={off || !clip.trim()}>
          {t("telefoon.control.send")}
        </Button>
      </form>
      <form
        className="tf-inline"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          if (url.trim())
            void run("url", { kind: "url", text: url.trim() }, t("telefoon.control.urlSent")).then((ok) => ok && setUrl(""));
        }}
      >
        <label htmlFor="tf-url">{t("telefoon.control.url")}</label>
        <input
          id="tf-url"
          type="url"
          value={url}
          placeholder={t("telefoon.control.urlPlaceholder")}
          maxLength={2000}
          onChange={(e) => setUrl(e.target.value)}
        />
        <Button type="submit" busy={busy === "url"} disabled={off || !url.trim()}>
          {t("telefoon.control.open")}
        </Button>
      </form>
    </section>
  );
}

// --- Bestanden -----------------------------------------------------------------------------------

interface FileRow {
  id: string;
  name: string;
  kind: string;
  size: number | null;
  modified_at: string;
}

function PhoneFiles({ phone, folderName }: { phone: Phone; folderName: string }): JSX.Element {
  const [folder, setFolder] = useState<{ id: string; name: string } | null>(null);
  const [files, setFiles] = useState<FileRow[] | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const off = !phone.enabled || !phone.online;

  const load = useCallback(async () => {
    try {
      const f = await getFolder();
      setFolder(f);
      const listing = await api.request<{ children: FileRow[] }>("GET", `/api/v1/files/${f.id}/children`);
      setFiles(
        listing.children
          .filter((c) => c.kind === "file")
          .sort((a, b) => b.modified_at.localeCompare(a.modified_at))
          .slice(0, 8),
      );
    } catch {
      setFiles([]);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);
  useReloadOn((e) => !!folder && (e.data as { parent_id?: string }).parent_id === folder.id, () => void load(), 500);

  const send = async (row: { id: string; name: string }) => {
    try {
      await sendFile(phone.id, row.id);
      toast(t("telefoon.files.sent", { name: row.name, phone: phone.name }), { kind: "ok" });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  };

  const upload = async (e: ChangeEvent<HTMLInputElement>) => {
    const chosen = [...(e.target.files ?? [])];
    e.target.value = "";
    if (!chosen.length) return;
    try {
      const f = folder ?? (await getFolder());
      for (const [i, file] of chosen.entries()) {
        setProgress(i / chosen.length);
        const id = await uploadFile(api, f.id, file, (x) => setProgress((i + x) / chosen.length), {
          meta: { conflict: "rename" },
        });
        if (id && !off) await send({ id, name: file.name });
      }
      if (off) toast(t("telefoon.files.uploadedOnly", { folder: f.name }), { kind: "ok" });
      void load();
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    } finally {
      setProgress(null);
    }
  };

  return (
    <section className="tf-block" aria-labelledby="tf-files">
      <h3 id="tf-files">{t("telefoon.files.title")}</h3>
      <p className="tf-hint">{t("telefoon.files.intro", { folder: folder?.name ?? folderName })}</p>
      <div className="tf-row">
        <input ref={input} type="file" multiple hidden onChange={(e) => void upload(e)} />
        <Button icon="upload" busy={progress !== null} onClick={() => input.current?.click()}>
          {t("telefoon.files.choose")}
        </Button>
        {folder && (
          <Link className="btn ghost" to={`/map/${folder.id}`}>
            {t("telefoon.files.openFolder", { folder: folder.name })}
          </Link>
        )}
        {progress !== null && <progress max={1} value={progress} aria-label={t("telefoon.files.progress")} />}
      </div>
      {files && files.length > 0 && (
        <ul className="tf-files">
          {files.map((f) => (
            <li key={f.id}>
              <span className="tf-file-name">{f.name}</span>
              <span className="tf-muted">{fmt.relative(f.modified_at)}</span>
              <Button variant="ghost" icon="send" disabled={off} onClick={() => void send(f)}>
                {t("telefoon.files.toPhone")}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

// --- Meldingen -----------------------------------------------------------------------------------

function PhoneNotes({ phone }: { phone: Phone }): JSX.Element {
  const [notes, setNotes] = useState<PhoneNote[] | null>(null);
  const [replying, setReplying] = useState<string | null>(null);
  const [text, setText] = useState("");
  const toasts = usePref("toasts");

  const load = useCallback(async () => {
    try {
      setNotes(await getNotes(phone.id));
    } catch {
      setNotes([]);
    }
  }, [phone.id]);
  useEffect(() => {
    void load();
  }, [load]);
  useReloadOn(
    (e) =>
      (e.type === "telefoon_melding" || e.type === "telefoon_melding_weg") &&
      (e.data as { device_id?: string }).device_id === phone.id,
    () => void load(),
    300,
  );

  const run = async (body: CommandIn) => {
    try {
      await sendCommand(phone.id, body);
      void load();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  };

  return (
    <section className="tf-block" aria-labelledby="tf-notes">
      <h3 id="tf-notes">{t("telefoon.notes.title")}</h3>
      <label className="check">
        <input type="checkbox" checked={toasts} onChange={(e) => setPref("toasts", e.target.checked)} />
        {t("telefoon.notes.toasts")}
      </label>
      {!phone.notifications && <p className="tf-hint">{t("telefoon.notes.noAccess")}</p>}
      {notes === null && <Spinner />}
      {notes && notes.length === 0 && phone.notifications && <p className="tf-muted">{t("telefoon.notes.empty")}</p>}
      {notes && notes.length > 0 && (
        <ul className="tf-notes">
          {notes.map((n) => (
            <li key={n.key}>
              <div className="tf-note-head">
                <strong>{n.app_name || n.app}</strong>
                {n.at > 0 && <span className="tf-muted">{fmt.relative(new Date(n.at).toISOString())}</span>}
              </div>
              {n.title && <div className="tf-note-title">{n.title}</div>}
              {n.text && <div className="tf-note-text">{n.text}</div>}
              {replying === n.key ? (
                <form
                  className="tf-inline"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (!text.trim()) return;
                    void run({ kind: "reply", key: n.key, text: text.trim() }).then(() => {
                      setReplying(null);
                      setText("");
                    });
                  }}
                >
                  <input
                    aria-label={t("telefoon.toast.replyLabel")}
                    value={text}
                    maxLength={2000}
                    onChange={(e) => setText(e.target.value)}
                  />
                  <Button type="submit" variant="primary" disabled={!text.trim()}>
                    {t("telefoon.toast.send")}
                  </Button>
                  <Button variant="ghost" onClick={() => setReplying(null)}>
                    {t("telefoon.cancel")}
                  </Button>
                </form>
              ) : (
                <div className="tf-row">
                  {n.can_reply && (
                    <Button variant="ghost" onClick={() => setReplying(n.key)}>
                      {t("telefoon.toast.reply")}
                    </Button>
                  )}
                  {n.actions.map((label, i) => (
                    <Button key={`${i}-${label}`} variant="ghost" onClick={() => void run({ kind: "action", key: n.key, index: i })}>
                      {label}
                    </Button>
                  ))}
                  {n.can_dismiss && (
                    <Button variant="ghost" onClick={() => void run({ kind: "dismiss", key: n.key })}>
                      {t("telefoon.toast.dismiss")}
                    </Button>
                  )}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

// --- Afstandsbediening ---------------------------------------------------------------------------

interface Choices {
  video: Card[];
  albums: AlbumCard[];
}

function useChoices(): Choices | null {
  const [choices, setChoices] = useState<Choices | null>(null);
  useEffect(() => {
    let live = true;
    (async () => {
      const out: Choices = { video: [], albums: [] };
      try {
        const home = await getHome();
        const seen = new Set<string>();
        for (const c of [...home.continue, ...home.next_up]) {
          if (c.node_id && !seen.has(c.node_id) && c.kind !== "show") {
            seen.add(c.node_id);
            out.video.push(c);
          }
        }
        out.video = out.video.slice(0, 12);
        const music = (await listLibraries()).filter((l) => l.kind === "music");
        for (const lib of music.slice(0, 2)) {
          const page = await listAlbums(lib.id, { sort: "added" });
          out.albums.push(...page.items.slice(0, 12));
        }
      } catch {
        // Media uit of geen bibliotheken: dan niets om te kiezen
      }
      if (live) setChoices(out);
    })();
    return () => {
      live = false;
    };
  }, []);
  return choices;
}

function videoLabel(c: Card): string {
  if (c.season != null && c.episode != null) return `${c.title} · S${c.season}E${c.episode}`;
  return c.year ? `${c.title} (${c.year})` : c.title;
}

function Remote({ players }: { players: Player[] }): JSX.Element {
  const others = players.filter((p) => p.id !== TAB_SID);
  const [chosen, setChosen] = useState<string | null>(null);
  const target = others.find((p) => p.id === chosen) ?? others[0] ?? null;
  const [seekTo, setSeekTo] = useState<number | null>(null);
  const choices = useChoices();
  const me = usePref("player");

  const send = async (body: ControlIn) => {
    if (!target) return;
    try {
      await control(target.id, body);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  };

  return (
    <section className="tf-block tf-remote" aria-labelledby="tf-remote">
      <h2 id="tf-remote">{t("telefoon.remote.title")}</h2>
      <p className="tf-hint">{t("telefoon.remote.intro")}</p>
      <label className="check">
        <input type="checkbox" checked={me} onChange={(e) => setPref("player", e.target.checked)} />
        {t("telefoon.remote.thisTab")}
      </label>
      {others.length === 0 ? (
        <p className="tf-muted">{t("telefoon.remote.none")}</p>
      ) : (
        <>
          <ul className="tf-players" aria-label={t("telefoon.remote.players")}>
            {others.map((p) => (
              <li key={p.id}>
                <button
                  type="button"
                  className="tf-player"
                  aria-pressed={target?.id === p.id}
                  onClick={() => setChosen(p.id)}
                >
                  <span className="tf-player-name">{p.name}</span>
                  <span className={`tf-player-status tf-status-${p.status}`}>{t(`telefoon.remote.status.${p.status}`)}</span>
                  <span className="tf-muted tf-player-what">{p.title || p.page}</span>
                </button>
              </li>
            ))}
          </ul>
          {target && (
            <div className="tf-remote-panel">
              <p className="tf-now">
                {target.title ? (
                  <>
                    <strong>{target.title}</strong>
                    {target.subtitle && <span> · {target.subtitle}</span>}
                  </>
                ) : (
                  <span className="tf-muted">{t("telefoon.remote.idle", { page: target.page })}</span>
                )}
              </p>
              {target.duration !== null && (
                <div className="tf-seek">
                  <span>{clock(seekTo ?? target.position)}</span>
                  <input
                    type="range"
                    min={0}
                    max={target.duration}
                    step={1}
                    value={seekTo ?? target.position ?? 0}
                    aria-label={t("telefoon.remote.seek")}
                    onChange={(e) => setSeekTo(Number(e.target.value))}
                    onPointerUp={() => {
                      if (seekTo !== null) void send({ action: "seek", value: seekTo });
                      setSeekTo(null);
                    }}
                    onKeyUp={() => {
                      if (seekTo !== null) void send({ action: "seek", value: seekTo });
                      setSeekTo(null);
                    }}
                  />
                  <span>{clock(target.duration)}</span>
                </div>
              )}
              <div className="tf-row">
                <IconButton
                  icon="chevron-left"
                  label={t("telefoon.control.previous")}
                  disabled={!target.can.includes("previous")}
                  onClick={() => void send({ action: "previous" })}
                />
                <Button onClick={() => void send({ action: "seekby", value: -10 })} disabled={!target.can.includes("seek")}>
                  {t("telefoon.remote.back", { n: 10 })}
                </Button>
                <IconButton
                  icon={target.status === "playing" ? "pause" : "play"}
                  label={target.status === "playing" ? t("telefoon.control.pause") : t("telefoon.control.play")}
                  disabled={!target.can.includes("toggle")}
                  onClick={() => void send({ action: "toggle" })}
                />
                <Button onClick={() => void send({ action: "seekby", value: 30 })} disabled={!target.can.includes("seek")}>
                  {t("telefoon.remote.forward", { n: 30 })}
                </Button>
                <IconButton
                  icon="chevron-right"
                  label={t("telefoon.control.next")}
                  disabled={!target.can.includes("next")}
                  onClick={() => void send({ action: "next" })}
                />
                {target.volume !== null && (
                  <label className="tf-volume">
                    <span>{t("telefoon.remote.volume")}</span>
                    <input
                      type="range"
                      min={0}
                      max={1}
                      step={0.05}
                      defaultValue={target.volume}
                      key={`${target.id}-${target.volume}`}
                      onChange={(e) => void send({ action: "volume", value: Number(e.target.value) })}
                    />
                  </label>
                )}
              </div>
              <h3>{t("telefoon.remote.playOn", { name: target.name })}</h3>
              {choices === null && <Spinner />}
              {choices && choices.video.length === 0 && choices.albums.length === 0 && (
                <p className="tf-muted">{t("telefoon.remote.nothingToPlay")}</p>
              )}
              {choices && choices.video.length > 0 && (
                <>
                  <h4>{t("telefoon.remote.continue")}</h4>
                  <ul className="tf-choices">
                    {choices.video.map((c) => (
                      <li key={c.node_id}>
                        <Button
                          variant="ghost"
                          icon="video"
                          onClick={() => void send({ action: "open", item: { kind: "video", id: c.node_id as string, title: c.title } })}
                        >
                          {videoLabel(c)}
                        </Button>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {choices && choices.albums.length > 0 && (
                <>
                  <h4>{t("telefoon.remote.albums")}</h4>
                  <ul className="tf-choices">
                    {choices.albums.map((a) => (
                      <li key={a.id}>
                        <Button
                          variant="ghost"
                          icon="album"
                          onClick={() => void send({ action: "open", item: { kind: "album", id: a.id, title: a.title } })}
                        >
                          {a.album_artist ? `${a.title} · ${a.album_artist}` : a.title}
                        </Button>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              <p className="tf-hint">{t("telefoon.remote.autoplay")}</p>
            </div>
          )}
        </>
      )}
    </section>
  );
}

// --- De pagina -----------------------------------------------------------------------------------

export default function TelefoonPage(): JSX.Element {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [chosen, setChosen] = useQueryParam("toestel");
  const [, setTick] = useState(0);

  const load = useCallback(async () => {
    try {
      setOverview(await getOverview());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  useReloadOn((e) => e.type === "telefoon" || e.type === "telefoon_spelers", () => void load(), 300);
  // De positie van wat speelt en "3 minuten geleden" blijven kloppen
  useEffect(() => {
    const id = setInterval(() => {
      setTick((n) => n + 1);
      void load();
    }, 10_000);
    return () => clearInterval(id);
  }, [load]);

  const devices = overview?.devices ?? [];
  const phone = devices.find((d) => d.id === chosen) ?? devices[0] ?? null;

  const rename = async (p: Phone) => {
    const name = await prompt({
      title: t("telefoon.actions.renameTitle"),
      label: t("telefoon.actions.name"),
      initial: p.name,
      confirm: t("telefoon.actions.save"),
    });
    if (!name?.trim()) return;
    try {
      await renamePhone(p.id, name.trim());
      void load();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  };

  const remove = async (p: Phone) => {
    const ok = await confirm({
      title: t("telefoon.actions.removeTitle", { name: p.name }),
      message: t("telefoon.actions.removeBody"),
      confirm: t("telefoon.actions.remove"),
      danger: true,
    });
    if (!ok) return;
    try {
      await removePhone(p.id);
      void load();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  };

  return (
    <main className="wide tf-page">
      <PageTitle>{t("telefoon.title")}</PageTitle>
      <p className="tf-intro">{t("telefoon.intro")}</p>
      {error && (
        <p className="tf-error" role="alert">
          {error}
        </p>
      )}
      {!overview && !error && <Spinner />}
      {overview && devices.length === 0 && (
        <EmptyState
          icon="phone"
          title={t("telefoon.setup.title")}
          action={
            <Link className="btn" to="/apps">
              {t("telefoon.setup.apps")}
            </Link>
          }
        >
          <p>{t("telefoon.setup.body")}</p>
        </EmptyState>
      )}
      {overview && phone && (
        <div className="tf-layout">
          {devices.length > 1 && (
            <ul className="tf-devices" aria-label={t("telefoon.list")}>
              {devices.map((d) => (
                <li key={d.id}>
                  <button
                    type="button"
                    className="tf-device"
                    aria-pressed={d.id === phone.id}
                    onClick={() => setChosen(d.id, { replace: true })}
                  >
                    <span className="tf-device-name">{d.name}</span>
                    <span className={`tf-reach ${d.online ? "on" : ""}`}>{statusText(d)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <section className="tf-detail" aria-labelledby="tf-name">
            <div className="tf-head">
              <h2 id="tf-name">{phone.name}</h2>
              <span className={`tf-reach ${phone.online ? "on" : ""}`}>{statusText(phone)}</span>
              <MenuButton
                label={t("telefoon.actions.more", { name: phone.name })}
                icon="more"
                items={[
                  { id: "rename", label: t("telefoon.actions.rename"), icon: "rename", onSelect: () => void rename(phone) },
                  {
                    id: "remove",
                    label: t("telefoon.actions.remove"),
                    icon: "trash",
                    danger: true,
                    separatorBefore: true,
                    onSelect: () => void remove(phone),
                  },
                ]}
              />
            </div>
            <p className="tf-facts">
              {[
                phone.battery !== null
                  ? t(phone.charging ? "telefoon.batteryCharging" : "telefoon.battery", { n: phone.battery })
                  : null,
                phone.network ? networkText(phone.network) : null,
                phone.model || null,
                phone.app_version ? t("telefoon.appVersion", { v: phone.app_version }) : null,
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
            <div className="tf-grid">
              <PhoneControls phone={phone} />
              <PhoneNotes phone={phone} />
              <PhoneFiles phone={phone} folderName={overview.folder} />
            </div>
          </section>
        </div>
      )}
      {overview && <Remote players={overview.players} />}
    </main>
  );
}
