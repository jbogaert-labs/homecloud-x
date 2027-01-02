// /energie (plugin energie, docs/energie.md): solar, use in the house and the grid in one picture,
// from Home Assistant through the server. Asked again every 10 seconds. A number is only on the
// screen while it is current: when the server or Home Assistant does not answer, or a sensor has
// no fresh value, the page says so and shows no number for it.
import { type JSX, lazy, Suspense, useEffect, useRef, useState } from "react";
import { usePolling } from "../admin/usePolling";
import { useCurrentUser } from "../currentUser";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import type { RouteProps } from "../router";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { balance, getNow, POLL_MS, type Reading, type Snapshot, type View, viewOf, watt } from "./api";
import "./energie.css";

const Settings = lazy(() => import("./Settings"));
const PLUGIN_LINK = "/beheer/plugins#plugin-energie";

/** Why a sensor has no current value, in words. */
function problemText(role: string, r: Reading): string {
  const part = t(`energie.roles.${role as "zon_vermogen"}`);
  if (r.state === "oud" && r.at) return t("energie.problem.oud", { part, time: fmt.time(r.at), value: r.value === null ? "?" : watt(r.value) });
  return t(`energie.problem.${r.state === "ok" ? "geen_waarde" : r.state}`, { part });
}

function Tile({ kind, label, value, sub }: { kind: string; label: string; value: number | null; sub?: string }): JSX.Element {
  return (
    <div className={`energie-tile ${kind}${value === null ? " unknown" : ""}`}>
      <span className="energie-tile-label">
        <Icon name={kind === "zon" ? "sun" : kind === "huis" ? "home" : "bolt"} />
        {label}
      </span>
      <span className="energie-tile-value">{value === null ? t("energie.unknown") : watt(value)}</span>
      {sub && <span className="energie-tile-sub">{sub}</span>}
    </div>
  );
}

function Bars({ view }: { view: View }): JSX.Element | null {
  const b = balance(view);
  if (!b) return null;
  const pct = (f: number) => ({ flexBasis: `${f * 100}%` });
  return (
    <div className="energie-bars">
      <div className="energie-bar-row">
        <span>{t("energie.from")}</span>
        <div className="energie-bar" role="img" aria-label={t("energie.fromText", { zon: fmt.percent(b.from.zon), net: fmt.percent(b.from.afname) })}>
          <span className="zon" style={pct(b.from.zon)} />
          <span className="afname" style={pct(b.from.afname)} />
        </div>
      </div>
      <div className="energie-bar-row">
        <span>{t("energie.to")}</span>
        <div className="energie-bar" role="img" aria-label={t("energie.toText", { huis: fmt.percent(b.to.huis), net: fmt.percent(b.to.injectie) })}>
          <span className="huis" style={pct(b.to.huis)} />
          <span className="injectie" style={pct(b.to.injectie)} />
        </div>
      </div>
      <ul className="energie-legend">
        {(["zon", "afname", "huis", "injectie"] as const).map((k) => (
          <li key={k}>
            <i className={k} />
            {t(`energie.${k}`)}
          </li>
        ))}
      </ul>
    </div>
  );
}

function headline(v: View): string {
  if (v.injectie !== null && v.injectie >= 10) return t("energie.headline.injectie", { value: watt(v.injectie) });
  if (v.afname !== null && v.afname >= 10) return t("energie.headline.afname", { value: watt(v.afname) });
  if (v.afname !== null && v.injectie !== null) return t("energie.headline.even");
  return t("energie.headline.unknown");
}

/** A text as a sentence: with one full stop at the end. */
function sentence(text: string): string {
  return `${text.replace(/[.\s]+$/, "")}.`;
}

function Offline({ view, snap, error, admin }: { view: View; snap: Snapshot | null; error: unknown; admin: boolean }): JSX.Element {
  if (view.reason === "laden") return <Spinner />;
  if (view.reason === "niet_ingesteld" || view.reason === "geen_sensoren") {
    return (
      <p className="energie-note">
        {t(`energie.setup.${view.reason}`)} {admin ? view.reason === "niet_ingesteld" && <Link to={PLUGIN_LINK}>{t("energie.setup.link")}</Link> : t("energie.setup.askAdmin")}
      </p>
    );
  }
  return (
    <p className="energie-alert" role="alert">
      {t(`energie.offline.${view.reason === "onbereikbaar" ? "ha" : view.reason === "verlopen" ? "verlopen" : "server"}`)}
      <small>
        {view.reason === "onbereikbaar" && snap?.message ? `${sentence(errorText({ code: snap.code, message: snap.message }))} ` : ""}
        {view.reason === "server" && error ? `${sentence(errorText(error))} ` : ""}
        {t("energie.offline.noNumbers")}
      </small>
    </p>
  );
}

export default function EnergiePage(_: RouteProps): JSX.Element {
  const admin = useCurrentUser()?.role === "admin";
  const receivedAt = useRef(0);
  const [open, setOpen] = useState(false);
  const [, setTick] = useState(0);
  const { data, error, reload } = usePolling(
    async (signal) => {
      const snap = await getNow(signal);
      receivedAt.current = Date.now();
      return snap;
    },
    POLL_MS,
    { timeoutMs: 15_000 },
  );
  // An answer that is not followed by a newer one goes off the screen by itself
  useEffect(() => {
    const timer = setInterval(() => setTick((n) => n + 1), 5000);
    return () => clearInterval(timer);
  }, []);

  const view = viewOf(data, receivedAt.current, error !== null);
  const net = view.injectie !== null && view.injectie >= 10 ? "injectie" : "afname";
  return (
    <main className="energie-page wide">
      <PageTitle actions={admin ? <Button onClick={() => setOpen((x) => !x)}>{t("energie.settings.title")}</Button> : undefined}>{t("energie.title")}</PageTitle>
      {admin && open && (
        <Suspense fallback={<Spinner />}>
          <Settings
            onSaved={() => {
              setOpen(false);
              void reload();
            }}
          />
        </Suspense>
      )}
      {!view.live ? (
        <Offline view={view} snap={data} error={error} admin={admin} />
      ) : (
        <section aria-live="polite" className="energie-page">
          <p className="energie-headline">{headline(view)}</p>
          <div className="energie-tiles">
            <Tile kind="zon" label={t("energie.zon")} value={view.zon} sub={data?.zon_aangenomen ? t("energie.zonAssumed") : undefined} />
            <Tile kind="huis" label={t("energie.huis")} value={view.huis} />
            <Tile kind={net} label={t(`energie.${net}`)} value={view[net]} />
          </div>
          <Bars view={view} />
          {view.problems.length > 0 && (
            <div className="energie-note" role="status">
              {t("energie.problem.title")}
              <ul>
                {view.problems.map((p) => (
                  <li key={p.role}>{problemText(p.role, p.reading)}</li>
                ))}
              </ul>
            </div>
          )}
          {data && <p className="energie-measured">{t("energie.measured", { time: new Date(data.at).toLocaleTimeString(undefined, { hour12: false }) })}</p>}
        </section>
      )}
    </main>
  );
}
