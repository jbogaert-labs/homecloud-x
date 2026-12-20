// Admin → Disk management (plugin schijfbeheer, docs/disk-management.md). Phase A only reads:
// per Proxmox node the disks with SMART health and life left, the ZFS pools, the Proxmox
// storages and the mount points of every container. Own chunk: with the plugin off the browser
// loads none of this.

import { type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, fmt, type MessageKey, t } from "../i18n";
import { Button } from "../ui/Button";
import { toast } from "../ui/toast";
import { diskTone, lifeTone, poolTone, SETUP_COMMANDS, type Tone, usedShare } from "./format";
import "./schijfbeheer.css";

const API = "/api/v1/schijfbeheer";

export interface Status {
  configured: boolean;
  url: string;
  token_id: string;
  has_secret: boolean;
  fingerprint: string;
  writes: boolean;
}

export interface Disk {
  devpath: string;
  model: string;
  vendor: string;
  serial: string;
  wwn: string;
  by_id: string;
  size: number | null;
  type: string;
  rpm: number | null;
  health: string;
  life_left: number | null;
  used: string;
  gpt: boolean;
  free: boolean;
}

export interface Pool {
  name: string;
  size: number | null;
  alloc: number | null;
  free: number | null;
  frag: number | null;
  dedup: number | null;
  health: string;
}

export interface Storage {
  storage: string;
  type: string;
  content: string[];
  active: boolean;
  enabled: boolean;
  shared: boolean;
  total: number | null;
  used: number | null;
  avail: number | null;
}

export interface Mount {
  key: string;
  volume: string;
  storage: string;
  bind: boolean;
  path: string;
  size: string;
  size_bytes: number | null;
  backup: boolean;
  readonly: boolean;
}

export interface Container {
  vmid: number;
  name: string;
  status: string;
  unprivileged: boolean;
  mounts: Mount[];
}

interface PartError {
  code: string;
  message: string;
  params: Record<string, unknown>;
}

type Part = "disks" | "pools" | "storages" | "containers";

export interface NodeView {
  node: string;
  online: boolean;
  disks: Disk[];
  pools: Pool[];
  storages: Storage[];
  containers: Container[];
  errors: Partial<Record<Part, PartError>>;
}

export interface Overview {
  version: string;
  nodes: NodeView[];
  checked_at: number;
}

function Badge({ tone, children }: { tone: Tone; children: string }): JSX.Element {
  return <span className={`badge ${tone}`}>{children}</span>;
}

function bytes(n: number | null): string {
  return n === null ? "–" : fmt.bytes(n);
}

function PartProblem({ part, error }: { part: Part; error?: PartError }): JSX.Element | null {
  if (!error) return null;
  return (
    <p role="alert" className="schijf-problem">
      {t("schijfbeheer.partError", { part: t(`schijfbeheer.parts.${part}`), error: errorText(error) })}
    </p>
  );
}

function Disks({ disks }: { disks: Disk[] }): JSX.Element {
  if (!disks.length) return <p className="muted">{t("schijfbeheer.none")}</p>;
  return (
    <div className="table-wrap">
      <table data-schijf="disks">
        <thead>
          <tr>
            <th>{t("schijfbeheer.disks.device")}</th>
            <th>{t("schijfbeheer.disks.model")}</th>
            <th>{t("schijfbeheer.disks.serial")}</th>
            <th>{t("schijfbeheer.disks.size")}</th>
            <th>{t("schijfbeheer.disks.type")}</th>
            <th>{t("schijfbeheer.disks.health")}</th>
            <th>{t("schijfbeheer.disks.life")}</th>
            <th>{t("schijfbeheer.disks.used")}</th>
          </tr>
        </thead>
        <tbody>
          {disks.map((d) => {
            const life = lifeTone(d.life_left);
            const type = ["hdd", "ssd", "nvme", "usb"].includes(d.type) ? d.type : "unknown";
            return (
              <tr key={d.devpath} data-disk={d.devpath}>
                <td>
                  <code>{d.devpath}</code>
                </td>
                <td>{d.model || "–"}</td>
                <td>
                  <code>{d.serial || "–"}</code>
                </td>
                <td>{bytes(d.size)}</td>
                <td>{t(`schijfbeheer.types.${type}` as MessageKey)}</td>
                <td>
                  <Badge tone={diskTone(d.health)}>{d.health}</Badge>
                </td>
                <td>{life === null ? "–" : <Badge tone={life}>{fmt.percent((d.life_left ?? 0) / 100)}</Badge>}</td>
                <td>{d.free ? <span className="badge ok">{t("schijfbeheer.disks.free")}</span> : d.used}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Pools({ pools }: { pools: Pool[] }): JSX.Element {
  if (!pools.length) return <p className="muted">{t("schijfbeheer.none")}</p>;
  return (
    <div className="table-wrap">
      <table data-schijf="pools">
        <thead>
          <tr>
            <th>{t("schijfbeheer.pools.name")}</th>
            <th>{t("schijfbeheer.pools.size")}</th>
            <th>{t("schijfbeheer.pools.used")}</th>
            <th>{t("schijfbeheer.pools.free")}</th>
            <th>{t("schijfbeheer.pools.frag")}</th>
            <th>{t("schijfbeheer.pools.health")}</th>
          </tr>
        </thead>
        <tbody>
          {pools.map((p) => {
            const share = usedShare(p.alloc, p.size);
            return (
              <tr key={p.name} data-pool={p.name}>
                <td>
                  <strong>{p.name}</strong>
                </td>
                <td>{bytes(p.size)}</td>
                <td>
                  {bytes(p.alloc)}
                  {share !== null && <span className="muted"> ({fmt.percent(share)})</span>}
                </td>
                <td>{bytes(p.free)}</td>
                <td>{p.frag === null ? "–" : fmt.percent(p.frag / 100)}</td>
                <td>
                  <Badge tone={poolTone(p.health)}>{p.health}</Badge>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Storages({ storages }: { storages: Storage[] }): JSX.Element {
  if (!storages.length) return <p className="muted">{t("schijfbeheer.none")}</p>;
  return (
    <div className="table-wrap">
      <table data-schijf="storages">
        <thead>
          <tr>
            <th>{t("schijfbeheer.storages.name")}</th>
            <th>{t("schijfbeheer.storages.type")}</th>
            <th>{t("schijfbeheer.storages.content")}</th>
            <th>{t("schijfbeheer.storages.usage")}</th>
          </tr>
        </thead>
        <tbody>
          {storages.map((s) => {
            const share = usedShare(s.used, s.total);
            return (
              <tr key={s.storage} data-storage={s.storage}>
                <td>
                  <strong>{s.storage}</strong>
                  {s.shared && <span className="muted"> · {t("schijfbeheer.storages.shared")}</span>}
                  {!s.active && <span className="badge degraded"> {t("schijfbeheer.storages.inactive")}</span>}
                </td>
                <td>{s.type}</td>
                <td>{s.content.join(", ") || "–"}</td>
                <td>
                  {bytes(s.used)} / {bytes(s.total)}
                  {share !== null && <span className="muted"> ({fmt.percent(share)})</span>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Containers({ containers }: { containers: Container[] }): JSX.Element {
  if (!containers.length) return <p className="muted">{t("schijfbeheer.none")}</p>;
  return (
    <div className="table-wrap">
      <table data-schijf="containers">
        <thead>
          <tr>
            <th>{t("schijfbeheer.containers.key")}</th>
            <th>{t("schijfbeheer.containers.path")}</th>
            <th>{t("schijfbeheer.containers.source")}</th>
            <th>{t("schijfbeheer.containers.size")}</th>
            <th>{t("schijfbeheer.containers.backup")}</th>
          </tr>
        </thead>
        {containers.map((c) => (
          <tbody key={c.vmid} data-ct={c.vmid}>
            <tr className="schijf-ct">
              <th colSpan={5} scope="rowgroup">
                {t("schijfbeheer.containers.ct", { vmid: String(c.vmid), name: c.name })}{" "}
                <span className="muted">
                  · {c.status} ·{" "}
                  {c.unprivileged ? t("schijfbeheer.containers.unprivileged") : t("schijfbeheer.containers.privileged")}
                </span>
              </th>
            </tr>
            {c.mounts.map((m) => (
              <tr key={m.key}>
                <td>
                  <code>{m.key}</code>
                </td>
                <td>
                  <code>{m.path || "–"}</code>
                  {m.readonly && <span className="muted"> · {t("schijfbeheer.containers.readonly")}</span>}
                </td>
                <td>
                  <code>{m.volume}</code>
                  {m.bind && <span className="muted"> · {t("schijfbeheer.containers.bind")}</span>}
                </td>
                <td>{m.size_bytes === null ? m.size || "–" : fmt.bytes(m.size_bytes)}</td>
                <td>{m.backup ? t("schijfbeheer.containers.yes") : t("schijfbeheer.containers.no")}</td>
              </tr>
            ))}
          </tbody>
        ))}
      </table>
    </div>
  );
}

function NodeSection({ n }: { n: NodeView }): JSX.Element {
  const id = `schijf-node-${n.node}`;
  const free = n.disks.filter((d) => d.free).length;
  return (
    <section aria-labelledby={id} className="schijf-node" data-node={n.node}>
      <h2 id={id}>
        {t("schijfbeheer.node", { node: n.node })}
        {!n.online && <span className="badge down"> {t("schijfbeheer.offline")}</span>}
      </h2>
      {n.online && (
        <>
          <h3>
            {t("schijfbeheer.parts.disks")}{" "}
            <span className="muted">
              {t("schijfbeheer.disks.summary", { count: String(n.disks.length), free: String(free) })}
            </span>
          </h3>
          <PartProblem part="disks" error={n.errors.disks} />
          <Disks disks={n.disks} />
          <h3>{t("schijfbeheer.parts.pools")}</h3>
          <PartProblem part="pools" error={n.errors.pools} />
          <Pools pools={n.pools} />
          <h3>{t("schijfbeheer.parts.storages")}</h3>
          <PartProblem part="storages" error={n.errors.storages} />
          <Storages storages={n.storages} />
          <h3>{t("schijfbeheer.parts.containers")}</h3>
          <PartProblem part="containers" error={n.errors.containers} />
          <Containers containers={n.containers} />
        </>
      )}
    </section>
  );
}

function Setup(): JSX.Element {
  const [before, after] = t("schijfbeheer.setupThen", { link: "\u0000" }).split("\u0000");
  return (
    <section aria-labelledby="schijf-setup" className="schijf-setup" data-schijf="setup">
      <h2 id="schijf-setup">{t("schijfbeheer.setupTitle")}</h2>
      <p>{t("schijfbeheer.setupIntro")}</p>
      <pre className="schijf-commands">{SETUP_COMMANDS}</pre>
      <p>
        {before}
        <a href="/beheer/plugins">{t("schijfbeheer.setupLink")}</a>
        {after}
      </p>
    </section>
  );
}

/** The fingerprint the server showed, when a TLS error carries it. */
function seenOf(e: unknown): string {
  const seen = (e as { params?: { seen?: unknown } } | null)?.params?.seen;
  return typeof seen === "string" ? seen : "";
}

export default function SchijfbeheerTab(): JSX.Element {
  const [status, setStatus] = useState<Status | null>(null);
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async (fresh: boolean) => {
    setBusy(true);
    try {
      const s = await api.request<Status>("GET", `${API}/status`);
      setStatus(s);
      if (s.configured) {
        setData(await api.request<Overview>("GET", `${API}/overview${fresh ? "?fresh=true" : ""}`));
        setError(null);
      }
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    void load(false);
  }, [load]);

  const test = async () => {
    setBusy(true);
    try {
      const r = await api.request<{ version: string; nodes: { node: string }[] }>("POST", `${API}/test`);
      toast(t("schijfbeheer.testOk", { version: r.version, nodes: fmt.list(r.nodes.map((n) => n.node)) }));
      setError(null);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  const seen = seenOf(error);
  return (
    <div className="schijfbeheer" data-admin="schijfbeheer">
      <h2 className="schijf-title">
        {t("schijfbeheer.title")} <span className="badge">{t("schijfbeheer.readOnly")}</span>
      </h2>
      <p className="muted">{t("schijfbeheer.intro")}</p>
      {status && !status.configured && <Setup />}
      {status?.configured && (
        <p className="schijf-actions">
          <Button onClick={() => void test()} disabled={busy}>
            {t("schijfbeheer.test")}
          </Button>
          <Button onClick={() => void load(true)} disabled={busy}>
            {t("schijfbeheer.refresh")}
          </Button>
          {data && (
            <span className="muted">
              {t("schijfbeheer.checkedAt", { when: fmt.time(new Date(data.checked_at * 1000)) })}
            </span>
          )}
        </p>
      )}
      {error !== null && (
        <div role="alert" className="schijf-problem">
          <p>{errorText(error)}</p>
          {seen && <p>{t("schijfbeheer.fingerprintSeen", { fp: seen })}</p>}
        </div>
      )}
      {!status && !error && <p>{t("common.loading")}</p>}
      {data?.nodes.map((n) => <NodeSection key={n.node} n={n} />)}
    </div>
  );
}
