// Admin → Disk management (plugin schijfbeheer, docs/disk-management.md). Phase A reads: per
// Proxmox node the disks with SMART health and life left, the ZFS pools, the Proxmox storages and
// the mount points of every container. Phase B (plugin option "Allow changes"): add or grow a
// mount point, create a ZFS pool (Changes.tsx). Own chunk: with the plugin off the browser loads
// none of this.

import { Fragment, type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, fmt, type MessageKey, t } from "../i18n";
import { Button } from "../ui/Button";
import { toast } from "../ui/toast";
import { type ChangeRequest, ChangeDialog } from "./Changes";
import { ZfsSection } from "./Zfs";
import {
  diskTone,
  flatten,
  lifeTone,
  poolTone,
  problemText,
  SETUP_COMMANDS,
  type Tone,
  usedShare,
  WRITE_COMMANDS,
} from "./format";
import "./schijfbeheer.css";

const API = "/api/v1/schijfbeheer";

export interface Problem {
  key: string;
  problem: string;
  node: string;
  item: string;
  value: string;
}

export interface Monitor {
  checked_at: string | null;
  error: string | null;
  error_code: string | null;
  problems: Problem[];
}

export interface Vdev {
  name: string;
  state: string;
  read: number;
  write: number;
  cksum: number;
  msg: string;
  children: Vdev[];
}

export interface PoolDetail {
  name: string;
  state: string;
  status: string;
  action: string;
  scan: string;
  scrubbing: boolean;
  last_scrub: string | null;
  errors: string;
  children: Vdev[];
}

export interface Smart {
  health: string;
  type: string;
  attributes: {
    id: number | null;
    name: string;
    value: string;
    worst: string;
    threshold: string;
    raw: string;
    fail: string;
  }[];
  text: string;
}

export interface Status {
  configured: boolean;
  url: string;
  token_id: string;
  has_secret: boolean;
  fingerprint: string;
  writes: boolean;
  /** An older server does not send it */
  monitor?: Monitor;
  /** Phase C: ClusterForge for the ZFS actions */
  cf?: { configured: boolean; url: string };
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

function SmartView({ node, disk }: { node: string; disk: string }): JSX.Element {
  const [data, setData] = useState<Smart | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    api
      .request<Smart>("GET", `${API}/nodes/${encodeURIComponent(node)}/smart?disk=${encodeURIComponent(disk)}`)
      .then(setData, setError);
  }, [node, disk]);
  if (error !== null) return <p role="alert">{errorText(error)}</p>;
  if (!data) return <p>{t("common.loading")}</p>;
  if (!data.attributes.length) return <pre className="schijf-commands">{data.text || data.health}</pre>;
  return (
    <table className="schijf-smart" data-schijf="smart">
      <thead>
        <tr>
          <th>{t("schijfbeheer.smartAttr.id")}</th>
          <th>{t("schijfbeheer.smartAttr.name")}</th>
          <th>{t("schijfbeheer.smartAttr.value")}</th>
          <th>{t("schijfbeheer.smartAttr.worst")}</th>
          <th>{t("schijfbeheer.smartAttr.threshold")}</th>
          <th>{t("schijfbeheer.smartAttr.raw")}</th>
        </tr>
      </thead>
      <tbody>
        {data.attributes.map((a) => (
          <tr key={`${a.id}-${a.name}`} className={a.fail && a.fail !== "-" ? "down" : undefined}>
            <td>{a.id ?? ""}</td>
            <td>{a.name}</td>
            <td>{a.value}</td>
            <td>{a.worst}</td>
            <td>{a.threshold}</td>
            <td>
              <code>{a.raw}</code>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Disks({ node, disks }: { node: string; disks: Disk[] }): JSX.Element {
  const [open, setOpen] = useState<string | null>(null);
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
            <th />
          </tr>
        </thead>
        <tbody>
          {disks.map((d) => {
            const life = lifeTone(d.life_left);
            const type = ["hdd", "ssd", "nvme", "usb"].includes(d.type) ? d.type : "unknown";
            return (
              <Fragment key={d.devpath}>
                <tr data-disk={d.devpath}>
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
                  <td className="actions">
                    <Button
                      aria-expanded={open === d.devpath}
                      onClick={() => setOpen(open === d.devpath ? null : d.devpath)}
                    >
                      {open === d.devpath ? t("schijfbeheer.hide") : t("schijfbeheer.smart")}
                    </Button>
                  </td>
                </tr>
                {open === d.devpath && (
                  <tr>
                    <td colSpan={9}>
                      <SmartView node={node} disk={d.devpath} />
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function PoolView({ node, name }: { node: string; name: string }): JSX.Element {
  const [data, setData] = useState<PoolDetail | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    api
      .request<PoolDetail>("GET", `${API}/nodes/${encodeURIComponent(node)}/pools/${encodeURIComponent(name)}`)
      .then(setData, setError);
  }, [node, name]);
  if (error !== null) return <p role="alert">{errorText(error)}</p>;
  if (!data) return <p>{t("common.loading")}</p>;
  return (
    <div className="schijf-pool" data-schijf="pool-detail">
      <dl className="schijf-facts">
        <dt>{t("schijfbeheer.pool.lastScrub")}</dt>
        <dd>
          {data.last_scrub ? fmt.date(data.last_scrub) : "–"}
          {data.scrubbing && <span className="badge degraded"> {t("schijfbeheer.pool.scrubbing")}</span>}
        </dd>
        <dt>{t("schijfbeheer.pool.scan")}</dt>
        <dd>{data.scan || "–"}</dd>
        <dt>{t("schijfbeheer.pool.errors")}</dt>
        <dd>{data.errors || "–"}</dd>
        {data.status && (
          <>
            <dt>{t("schijfbeheer.pool.status")}</dt>
            <dd>{data.status}</dd>
          </>
        )}
        {data.action && (
          <>
            <dt>{t("schijfbeheer.pool.action")}</dt>
            <dd>{data.action}</dd>
          </>
        )}
      </dl>
      <table className="schijf-vdevs">
        <thead>
          <tr>
            <th>{t("schijfbeheer.pool.device")}</th>
            <th>{t("schijfbeheer.pool.state")}</th>
            <th>{t("schijfbeheer.pool.read")}</th>
            <th>{t("schijfbeheer.pool.write")}</th>
            <th>{t("schijfbeheer.pool.cksum")}</th>
          </tr>
        </thead>
        <tbody>
          {flatten(data.children).map(({ v, depth, path }) => (
            <tr key={path}>
              <td style={{ paddingLeft: `${0.5 + depth * 1.25}rem` }}>
                <code>{v.name}</code>
                {v.msg && <span className="muted"> · {v.msg}</span>}
              </td>
              <td>
                <Badge tone={poolTone(v.state)}>{v.state || "–"}</Badge>
              </td>
              <td className={v.read ? "down" : undefined}>{v.read}</td>
              <td className={v.write ? "down" : undefined}>{v.write}</td>
              <td className={v.cksum ? "down" : undefined}>{v.cksum}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Pools({ node, pools }: { node: string; pools: Pool[] }): JSX.Element {
  const [open, setOpen] = useState<string | null>(null);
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
            <th />
          </tr>
        </thead>
        <tbody>
          {pools.map((p) => {
            const share = usedShare(p.alloc, p.size);
            return (
              <Fragment key={p.name}>
                <tr data-pool={p.name}>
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
                  <td className="actions">
                    <Button aria-expanded={open === p.name} onClick={() => setOpen(open === p.name ? null : p.name)}>
                      {open === p.name ? t("schijfbeheer.hide") : t("schijfbeheer.details")}
                    </Button>
                  </td>
                </tr>
                {open === p.name && (
                  <tr>
                    <td colSpan={7}>
                      <PoolView node={node} name={p.name} />
                    </td>
                  </tr>
                )}
              </Fragment>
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

type Ask = ((req: ChangeRequest) => void) | null;

function Containers({
  node,
  containers,
  storages,
  ask,
}: {
  node: string;
  containers: Container[];
  storages: Storage[];
  ask: Ask;
}): JSX.Element {
  const cols = ask ? 6 : 5;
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
            {ask && <th />}
          </tr>
        </thead>
        {containers.map((c) => (
          <tbody key={c.vmid} data-ct={c.vmid}>
            <tr className="schijf-ct">
              <th colSpan={cols} scope="rowgroup">
                {t("schijfbeheer.containers.ct", { vmid: String(c.vmid), name: c.name })}{" "}
                <span className="muted">
                  · {c.status} ·{" "}
                  {c.unprivileged ? t("schijfbeheer.containers.unprivileged") : t("schijfbeheer.containers.privileged")}
                </span>
                {ask && (
                  <>
                    {" "}
                    <Button variant="link" onClick={() => ask({ kind: "mount", node, ct: c, storages })}>
                      {t("schijfbeheer.change.addMount")}
                    </Button>
                  </>
                )}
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
                {ask && (
                  <td className="actions">
                    {!m.bind && (
                      <Button onClick={() => ask({ kind: "grow", node, ct: c, mount: m })}>
                        {t("schijfbeheer.change.grow")}
                      </Button>
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        ))}
      </table>
    </div>
  );
}

function NodeSection({ n, ask, zfs }: { n: NodeView; ask: Ask; zfs: boolean }): JSX.Element {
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
          <Disks node={n.node} disks={n.disks} />
          <h3>
            {t("schijfbeheer.parts.pools")}
            {ask && free > 0 && (
              <>
                {" "}
                <Button variant="link" onClick={() => ask({ kind: "pool", node: n.node, disks: n.disks })}>
                  {t("schijfbeheer.change.createPool")}
                </Button>
              </>
            )}
          </h3>
          <PartProblem part="pools" error={n.errors.pools} />
          <Pools node={n.node} pools={n.pools} />
          <h3>{t("schijfbeheer.parts.storages")}</h3>
          <PartProblem part="storages" error={n.errors.storages} />
          <Storages storages={n.storages} />
          <h3>{t("schijfbeheer.parts.containers")}</h3>
          <PartProblem part="containers" error={n.errors.containers} />
          <Containers node={n.node} containers={n.containers} storages={n.storages} ask={ask} />
          {zfs && <ZfsSection node={n.node} disks={n.disks} containers={n.containers} writes={ask !== null} />}
        </>
      )}
    </section>
  );
}

function MonitorView({ m, busy, onCheck }: { m: Monitor; busy: boolean; onCheck: () => void }): JSX.Element {
  return (
    <section aria-labelledby="schijf-check" className="schijf-check" data-schijf="monitor">
      <h2 id="schijf-check">{t("schijfbeheer.check.title")}</h2>
      <p className="muted">{t("schijfbeheer.check.intro")}</p>
      <p className="schijf-actions">
        <Button onClick={onCheck} disabled={busy}>
          {t("schijfbeheer.check.now")}
        </Button>
        <span className="muted">
          {m.checked_at
            ? t("schijfbeheer.check.last", { when: fmt.relative(m.checked_at) })
            : t("schijfbeheer.check.never")}
        </span>
      </p>
      {m.error && (
        <p role="alert" className="schijf-problem">
          {t("schijfbeheer.check.failed", { error: errorText({ code: m.error_code, message: m.error }) })}
        </p>
      )}
      {m.checked_at && !m.problems.length && <p className="badge ok">{t("schijfbeheer.check.ok")}</p>}
      {m.problems.length > 0 && (
        <ul className="schijf-problems">
          {m.problems.map((p) => (
            <li key={p.key} data-problem={p.key}>
              <Badge tone={["disk_failed", "pool_state"].includes(p.problem) ? "down" : "degraded"}>
                {problemText(p)}
              </Badge>
            </li>
          ))}
        </ul>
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
  const [change, setChange] = useState<ChangeRequest | null>(null);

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

  const checkNow = async () => {
    setBusy(true);
    try {
      const m = await api.request<Monitor>("POST", `${API}/check`);
      setStatus((s) => (s ? { ...s, monitor: m } : s));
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
        {t("schijfbeheer.title")}{" "}
        {status?.writes ? (
          <span className="badge degraded">{t("schijfbeheer.change.writesOn")}</span>
        ) : (
          <span className="badge">{t("schijfbeheer.readOnly")}</span>
        )}
      </h2>
      <p className="muted">{t("schijfbeheer.intro")}</p>
      {status?.writes && (
        <details className="schijf-write-role">
          <summary>{t("schijfbeheer.change.roleTitle")}</summary>
          <p>{t("schijfbeheer.change.roleIntro")}</p>
          <pre className="schijf-commands">{WRITE_COMMANDS}</pre>
        </details>
      )}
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
      {status?.configured && status.monitor && (
        <MonitorView m={status.monitor} busy={busy} onCheck={() => void checkNow()} />
      )}
      {data?.nodes.map((n) => (
        <NodeSection key={n.node} n={n} ask={status?.writes ? setChange : null} zfs={!!status?.cf?.configured} />
      ))}
      {change && <ChangeDialog req={change} onClose={() => setChange(null)} onDone={() => void load(true)} />}
    </div>
  );
}
