// Beheer → Crashreporter (Jonas 19/12): fouten van de server en de web-app bekijken, aan/uit zetten,
// exporteren als bestand en met één klik een bugmelding op GitHub openen, met het formulier
// .github/ISSUE_TEMPLATE/bug_report.yml al ingevuld (versie, installatie, logs). De API staat in
// api/app/routers/crashreporter.py. Eigen chunk en eigen gebied (crashreporter).

import { type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { toast } from "../ui/toast";
import "./crashreporter.css";

const API = "/api/v1/crashreporter";
/** GitHub weigert adressen boven ~8 KB; de logs in de melding blijven daaronder. */
const MAX_LOG = 5000;

export interface Crash {
  id: string;
  time: string;
  kind: "server" | "web";
  level: string;
  node: string;
  version: string;
  source: string;
  message: string;
  detail: string;
  url?: string;
  user_agent?: string;
  repeats: number;
}

export interface SystemInfo {
  version: string;
  commit: string;
  build_date: string;
  mode: string;
  node: string;
  python: string;
  os: string;
  repo: string;
  install: string;
  issues_url: string;
}

export interface Overview {
  config: { enabled: boolean; client: boolean };
  system: SystemInfo;
  total: number;
  counts: { server: number; web: number };
  entries: Crash[];
}

function saveBlob(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Eén crash als tekst (voor kopiëren en de bugmelding). */
export function crashText(c: Crash): string {
  const lines = [`[${c.time}] ${c.kind} ${c.level} (${c.node}, ${c.version}) ${c.source}`];
  if (c.url) lines.push(`url: ${c.url}`);
  if (c.user_agent) lines.push(`browser: ${c.user_agent}`);
  // Een stack van de browser begint zelf al met de melding
  if (!c.detail.startsWith(c.message)) lines.push(c.message);
  if (c.detail) lines.push(c.detail.trimEnd());
  return lines.join("\n");
}

// Private IPv4 addresses (10/8, 172.16/12, 192.168/16, 127/8)
const PRIVATE_IP = /\b(?:10|127)(?:\.\d{1,3}){3}\b|\b192\.168(?:\.\d{1,3}){2}\b|\b172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}\b/g;

/** Text for a public bug report: no addresses of the home network. The host of this server
 * becomes "media.example.com", private IP addresses "192.168.0.x" and the node name "node"
 * (security review 20/12: the report goes to a public GitHub repo). */
export function forPublic(text: string, host = typeof location === "undefined" ? "" : location.host, node = ""): string {
  let out = text;
  const name = host.split(":")[0];
  for (const h of [host, name]) if (h) out = out.split(h).join("media.example.com");
  if (node && node !== "local") out = out.split(node).join("node");
  return out.replace(PRIVATE_IP, "192.168.0.x");
}

/** Het adres van een nieuwe bugmelding op GitHub met het formulier bug_report.yml ingevuld. Met
 * een crash: zijn melding als titel en zijn tekst als logs (ingekort tot MAX_LOG tekens, het eind
 * van een traceback is het belangrijkst). */
export function issueUrl(system: SystemInfo, crash?: Crash | null): string {
  const q = new URLSearchParams();
  q.set("template", "bug_report.yml");
  q.set("labels", "bug");
  const version = system.commit ? `${system.version} (${system.commit.slice(0, 7)})` : system.version;
  q.set("version", version);
  if (system.install) q.set("install", system.install);
  if (crash) {
    q.set("title", forPublic(`[crash] ${crash.message.split("\n")[0].slice(0, 120)}`, undefined, crash.node));
    let log = forPublic(crashText(crash), undefined, crash.node);
    if (log.length > MAX_LOG) log = `…\n${log.slice(-MAX_LOG)}`;
    q.set("logs", log);
    q.set("what", `${crash.kind === "web" ? "Web app" : "Server"} crash (${crash.source}).\n\n`);
  }
  q.set("logs", `${q.get("logs") ?? ""}\n\n${system.os} · Python ${system.python} · ${system.mode}`.trim());
  return `${system.issues_url}?${q.toString()}`;
}

function Facts({ s }: { s: SystemInfo }): JSX.Element {
  return (
    <dl className="crash-facts">
      <dt>{t("crashreporter.version")}</dt>
      <dd>
        {s.version}
        {s.commit && <code> {s.commit.slice(0, 7)}</code>}
      </dd>
      <dt>{t("crashreporter.node")}</dt>
      <dd>
        {s.node} ({s.mode === "cluster" ? t("crashreporter.cluster") : t("crashreporter.standalone")})
      </dd>
      <dt>{t("crashreporter.system")}</dt>
      <dd>{t("crashreporter.systemLine", { os: s.os, python: s.python })}</dd>
    </dl>
  );
}

function Row({ c, system }: { c: Crash; system: SystemInfo }): JSX.Element {
  const copy = (): void => {
    navigator.clipboard?.writeText(crashText(c)).then(
      () => toast(t("crashreporter.copied")),
      () => toast(t("crashreporter.copyFailed")),
    );
  };
  return (
    <li className="crash" data-crash={c.id}>
      <details>
        <summary>
          <span className={`crash-kind crash-${c.kind}`}>{t(`crashreporter.kinds.${c.kind}`)}</span>{" "}
          <time dateTime={c.time}>{fmt.dateTime(c.time)}</time> <strong>{c.message.split("\n")[0]}</strong>
          {c.repeats > 0 && <span className="muted"> {t("crashreporter.repeats", { n: c.repeats })}</span>}
        </summary>
        <p className="muted">
          {c.source} · {c.node} · {c.version}
          {c.url && ` · ${c.url}`}
        </p>
        <pre className="crash-detail">{crashText(c)}</pre>
        <p className="crash-actions">
          <Button onClick={copy}>{t("crashreporter.copy")}</Button>
          <a className="btn" href={issueUrl(system, c)} target="_blank" rel="noreferrer noopener">
            {t("crashreporter.reportThis")}
          </a>
        </p>
      </details>
    </li>
  );
}

export default function CrashreporterTab(): JSX.Element {
  const [o, setO] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [kind, setKind] = useState<"" | "server" | "web">("");

  const load = useCallback(async () => {
    try {
      setO(await api.request<Overview>("GET", API));
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  const setConfig = async (change: Partial<Overview["config"]>): Promise<void> => {
    try {
      await api.request("PUT", `${API}/config`, change);
      await load();
    } catch (e) {
      toast(errorText(e));
    }
  };

  const exportAs = async (format: "txt" | "json"): Promise<void> => {
    try {
      const res = await api.rawRequest(`${API}/export?format=${format}`);
      const name = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") ?? "")?.[1];
      saveBlob(await res.blob(), name ?? `crashreport.${format}`);
    } catch (e) {
      toast(errorText(e));
    }
  };

  const testCrash = async (): Promise<void> => {
    try {
      await api.request("POST", `${API}/test`);
      await load();
      toast(t("crashreporter.testDone"));
    } catch (e) {
      toast(errorText(e));
    }
  };

  const clear = async (): Promise<void> => {
    if (!(await confirm({
        title: t("crashreporter.clearTitle"),
        message: t("crashreporter.clearText"),
        confirm: t("crashreporter.clear"),
        danger: true,
      })))
      return;
    try {
      await api.request("DELETE", API);
      await load();
    } catch (e) {
      toast(errorText(e));
    }
  };

  if (!o) return <p>{error ?? t("common.loading")}</p>;
  const shown = kind ? o.entries.filter((c) => c.kind === kind) : o.entries;
  return (
    <div className="crashreporter" data-admin="crashreporter">
      <section aria-labelledby="crash-setup">
        <h2 id="crash-setup">{t("crashreporter.title")}</h2>
        <p className="muted">{t("crashreporter.intro")}</p>
        <label className="check">
          <input type="checkbox" checked={o.config.enabled} onChange={(e) => void setConfig({ enabled: e.target.checked })} />
          {t("crashreporter.enabled")}
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={o.config.client}
            disabled={!o.config.enabled}
            onChange={(e) => void setConfig({ client: e.target.checked })}
          />
          {t("crashreporter.client")}
        </label>
        <Facts s={o.system} />
        <p className="crash-actions">
          <Button onClick={() => void exportAs("txt")}>{t("crashreporter.exportTxt")}</Button>
          <Button onClick={() => void exportAs("json")}>{t("crashreporter.exportJson")}</Button>
          <a className="btn" href={issueUrl(o.system)} target="_blank" rel="noreferrer noopener" data-admin="crash-github">
            {t("crashreporter.reportBug")}
          </a>
          <Button onClick={() => void testCrash()} disabled={!o.config.enabled}>
            {t("crashreporter.test")}
          </Button>
          <Button onClick={() => void clear()} disabled={o.total === 0}>
            {t("crashreporter.clear")}
          </Button>
        </p>
        <p className="muted">{t("crashreporter.privacy")}</p>
      </section>
      <section aria-labelledby="crash-list">
        <h2 id="crash-list">{t("crashreporter.list", { n: o.total })}</h2>
        <p role="group" aria-label={t("crashreporter.filter")} className="crash-filter">
          {(["", "server", "web"] as const).map((k) => (
            <Button key={k || "all"} aria-pressed={kind === k} onClick={() => setKind(k)}>
              {k ? `${t(`crashreporter.kinds.${k}`)} (${o.counts[k]})` : t("crashreporter.all")}
            </Button>
          ))}
          <Button onClick={() => void load()}>{t("crashreporter.reload")}</Button>
        </p>
        {shown.length === 0 ? (
          <p className="muted">{t("crashreporter.none")}</p>
        ) : (
          <ul className="crash-list">
            {shown.map((c) => (
              <Row key={c.id} c={c} system={o.system} />
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
