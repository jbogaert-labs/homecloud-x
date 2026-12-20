// /streaming (plugin streaming, docs/streaming.md): bekende streamingdiensten vanuit Media.
//
// Wat kan en wat niet (Jonas 19-12):
// - Netflix, Prime Video, Apple TV, Disney+, YouTube en YouTube Music verbieden inbedden
//   (X-Frame-Options / frame-ancestors) en spelen hun video alleen met DRM in hun eigen site of
//   app. Die openen in een eigen venster (een gewone link met target _blank: nooit tegengehouden
//   als pop-up). De Android-app start hun eigen app.
// - Stremio Web en eigen diensten: ingebed als de site het toestaat (de server kijkt de headers
//   na, api/app/streaming/inbedden.py), anders in een eigen venster.
// - Mijn spelers: een link van Spotify, Apple Music, Deezer, SoundCloud, Tidal of YouTube wordt
//   de officiële speler van die dienst in de pagina.
import { type CSSProperties, type FormEvent, type JSX, useCallback, useEffect, useRef, useState } from "react";
import { useCurrentUser } from "../currentUser";
import { errorText, locale, t } from "../i18n";
import { originOf } from "../inbedden/embed";
import { useFrameBlocked } from "../inbedden/useFrameBlocked";
import { Link } from "../links";
import type { RouteProps } from "../router";
import { isTv } from "../tv/mode";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { addPin, embed, type Overview, overview, type Pin, removePin, type Service } from "./api";
import {
  groups,
  hue,
  initials,
  noteOf,
  openMode,
  PLAYER_ALLOW,
  playerHeight,
  serviceName,
  SITE_ALLOW,
  SITE_SANDBOX,
} from "./open";
import "./streaming.css";

function OpenLink({ href, primary }: { href: string; primary?: boolean }): JSX.Element {
  return (
    <a className={primary ? "btn primary" : "btn"} href={href} target="_blank" rel="noopener noreferrer">
      <Icon name="link" size={16} /> {t("streaming.window")}
    </a>
  );
}

function ServiceCard({
  service,
  probed,
  onOpen,
}: {
  service: Service;
  probed: Record<string, boolean | undefined>;
  onOpen: (s: Service) => void;
}): JSX.Element {
  const mode = openMode(service, probed);
  const note = noteOf(service, locale());
  return (
    <li className="streaming-card">
      <div
        className="streaming-tile"
        style={{ "--streaming-hue": hue(service.name) } as CSSProperties}
        aria-hidden="true"
      >
        {initials(service.name)}
      </div>
      <div className="streaming-card-body">
        <h3>{service.name}</h3>
        <p className="muted streaming-mode">
          {mode === "frame"
            ? t("streaming.mode.frame")
            : mode === "wait"
              ? t("streaming.mode.wait")
              : t("streaming.mode.window")}
        </p>
        {note && <p className="streaming-note">{note}</p>}
        <div className="streaming-actions">
          {mode === "frame" && (
            <Button variant="primary" icon="play" onClick={() => onOpen(service)}>
              {t("streaming.open")}
            </Button>
          )}
          {mode === "wait" && <Spinner inline />}
          <OpenLink href={service.web} primary={mode === "window"} />
        </div>
      </div>
    </li>
  );
}

function SiteFrame({ service, onClose }: { service: Service; onClose: () => void }): JSX.Element {
  const [round, setRound] = useState(0);
  const blocked = useFrameBlocked(service.web);
  return (
    <section className="streaming-site" aria-label={service.name}>
      <div className="streaming-site-bar">
        <Button icon="chevron-left" onClick={onClose}>
          {t("streaming.back")}
        </Button>
        <strong>{service.name}</strong>
        <span className="streaming-site-spacer" />
        <Button icon="rotate" onClick={() => setRound(round + 1)}>
          {t("streaming.reload")}
        </Button>
        <OpenLink href={service.web} />
      </div>
      {blocked && <p role="alert">{t("streaming.blocked")}</p>}
      <iframe
        key={round}
        className="streaming-site-frame"
        src={service.web}
        title={t("streaming.frame", { name: service.name })}
        referrerPolicy="no-referrer"
        allow={SITE_ALLOW}
        sandbox={SITE_SANDBOX}
        allowFullScreen
      />
      <p className="muted streaming-hint">{t("streaming.siteHint")}</p>
    </section>
  );
}

function PinPlayer({ pin, onRemove }: { pin: Pin; onRemove: (p: Pin) => void }): JSX.Element {
  const box = useRef<HTMLLIElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = box.current;
    if (!el || !pin.video) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, [pin.video]);
  const name = serviceName(pin.service);
  const title = pin.title || `${name} · ${t(`streaming.kinds.${pin.kind}` as "streaming.kinds.track")}`;
  return (
    <li ref={box} className="streaming-pin">
      <div className="streaming-pin-head">
        <strong>{title}</strong>
        <span className="streaming-site-spacer" />
        <a className="btn ghost" href={pin.link} target="_blank" rel="noopener noreferrer">
          <Icon name="link" size={16} /> {t("streaming.atService", { name })}
        </a>
        <Button
          variant="ghost"
          icon="trash"
          aria-label={t("streaming.pins.remove", { title })}
          onClick={() => onRemove(pin)}
        />
      </div>
      <iframe
        className="streaming-player"
        src={pin.url}
        title={t("streaming.frame", { name: title })}
        height={playerHeight(pin, width)}
        allow={PLAYER_ALLOW}
        loading="lazy"
        referrerPolicy="strict-origin-when-cross-origin"
        allowFullScreen
      />
    </li>
  );
}

function Pins({ pins, onChange }: { pins: Pin[]; onChange: (p: Pin[]) => void }): JSX.Element {
  const [link, setLink] = useState("");
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!link.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const pin = await addPin(link.trim(), title.trim());
      onChange([pin, ...pins.filter((p) => p.url !== pin.url)]);
      setLink("");
      setTitle("");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const remove = async (pin: Pin) => {
    try {
      await removePin(pin.id);
      onChange(pins.filter((p) => p.id !== pin.id));
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    }
  };

  return (
    <section className="streaming-section" aria-labelledby="streaming-pins">
      <h2 id="streaming-pins">{t("streaming.pins.title")}</h2>
      <p className="muted">{t("streaming.pins.intro")}</p>
      <form className="streaming-pin-form" onSubmit={submit}>
        <label className="streaming-field">
          <span>{t("streaming.pins.link")}</span>
          <input
            type="text"
            inputMode="url"
            value={link}
            onChange={(e) => setLink(e.target.value)}
            // i18n-ignore: een voorbeeldadres, geen tekst
            placeholder="https://open.spotify.com/playlist/…"
            aria-invalid={error ? true : undefined}
          />
        </label>
        <label className="streaming-field">
          <span>{t("streaming.pins.name")}</span>
          <input type="text" value={title} maxLength={80} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <Button type="submit" variant="primary" busy={busy} disabled={!link.trim()}>
          {t("streaming.pins.add")}
        </Button>
      </form>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      {pins.length === 0 ? (
        <p className="muted">{t("streaming.pins.empty")}</p>
      ) : (
        <ul className="streaming-pins">
          {pins.map((p) => (
            <PinPlayer key={p.id} pin={p} onRemove={remove} />
          ))}
        </ul>
      )}
    </section>
  );
}

export default function StreamingPage(_: RouteProps): JSX.Element {
  const user = useCurrentUser();
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [probed, setProbed] = useState<Record<string, boolean | undefined>>({});
  const [active, setActive] = useState<Service | null>(null);

  useEffect(() => {
    let live = true;
    overview().then(
      (d) => {
        if (!live) return;
        setData(d);
        // Mag Stremio Web (of een eigen dienst) ingebed? Eén vraag per dienst, tegelijk
        for (const s of d.services.filter((x) => x.mode === "probe")) {
          embed(s.id).then(
            (r) => live && setProbed((p) => ({ ...p, [s.id]: r.embed && originOf(r.url) !== "" })),
            () => live && setProbed((p) => ({ ...p, [s.id]: false })),
          );
        }
      },
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, []);

  const setPins = useCallback((pins: Pin[]) => setData((d) => (d ? { ...d, pins } : d)), []);

  if (active) {
    return (
      <main className="wide streaming-page streaming-embedded">
        <SiteFrame service={active} onClose={() => setActive(null)} />
      </main>
    );
  }

  const { video, music } = groups(data?.services ?? []);
  const card = (s: Service) => <ServiceCard key={s.id} service={s} probed={probed} onOpen={setActive} />;

  return (
    <main className="wide streaming-page">
      <PageTitle>{t("streaming.title")}</PageTitle>
      <p className="muted">{t("streaming.intro")}</p>
      {isTv() && <p className="streaming-tv">{t("streaming.tv")}</p>}
      {error && <p role="alert">{error}</p>}
      {!data && !error && <Spinner />}
      {data && (
        <>
          {video.length > 0 && (
            <section className="streaming-section" aria-labelledby="streaming-video">
              <h2 id="streaming-video">{t("streaming.video")}</h2>
              <ul className="streaming-grid">{video.map(card)}</ul>
            </section>
          )}
          {music.length > 0 && (
            <section className="streaming-section" aria-labelledby="streaming-music">
              <h2 id="streaming-music">{t("streaming.music")}</h2>
              <ul className="streaming-grid">{music.map(card)}</ul>
            </section>
          )}
          <Pins pins={data.pins} onChange={setPins} />
          <details className="streaming-section streaming-why">
            <summary>{t("streaming.why.title")}</summary>
            <p>{t("streaming.why.drm")}</p>
            <p>{t("streaming.why.music")}</p>
            <p>{t("streaming.why.apps")}</p>
            {user?.role === "admin" && (
              <p>
                <Link to="/beheer/plugins#plugin-streaming">{t("streaming.why.admin")}</Link>
              </p>
            )}
          </details>
        </>
      )}
    </main>
  );
}
