// Admin → Disk management, phase C: ZFS through ClusterForge (app/schijfbeheer/cf.py, zfs.py,
// snapshots.py). Per node, on request: the pools with their devices, the datasets, the snapshots
// and their schedules, and the ARC. Every change goes as in phase B: a form, the dry run from
// ClusterForge (exact command, warnings), type the name of what it touches, your password, run.

import { type FormEvent, type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, fmt, type MessageKey, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";
import { type PlanOut, Review } from "./Changes";
import { diskPath, LAYOUTS, layoutFits, PROPS, type ZfsLayout } from "./format";
import type { Container, Disk } from "./SchijfbeheerTab";

const API = "/api/v1/schijfbeheer";

export interface ZfsDevice {
  path: string;
  class: string;
  parent: string;
  state: string;
}

export interface ZfsPool {
  name: string;
  size: number;
  alloc: number;
  free: number;
  frag: number | null;
  cap: number;
  health: string;
  autoexpand: boolean;
  autotrim: boolean;
  layout: string;
  scrubbing: boolean;
  devices: ZfsDevice[];
}

export interface ZfsDataset {
  name: string;
  type: string;
  used: number;
  avail: number;
  refer: number;
  mountpoint: string;
  compression: string;
  recordsize: string;
  atime: string;
  sync: string;
  quota: number;
  reservation: number;
  compressratio: string;
}

export interface ZfsSnapshot {
  name: string;
  used: number;
  refer: number;
  created: number;
}

export interface ZfsState {
  zfs: boolean;
  pools: ZfsPool[];
  datasets: ZfsDataset[];
  snapshots: ZfsSnapshot[];
  truncated: boolean;
  arc: { max: number; configured: number | null; size: number; c_max: number; hits: number; misses: number };
  mem_total: number;
  devices_known: boolean;
  /** Pools zpool import finds (phase D: moving off TrueNAS). */
  importable?: { name: string; id: string; state: string; other_system: boolean }[];
}

export interface Schedule {
  id: string;
  node: string;
  dataset: string;
  every: "hourly" | "daily" | "weekly";
  keep: number;
  recursive: boolean;
  last_run: string | null;
  last_error: string | null;
}

type Params = Record<string, unknown>;

/** What a dialog asks before the dry run: nothing (fixed params), disks, or fields. */
export interface ZfsAsk {
  action: string;
  title: string;
  params: Params;
  form?: "layout" | "disks" | "disk" | "dataset_create" | "dataset_set" | "snapshot" | "arc" | "import" | "bind";
  dataset?: ZfsDataset;
  arc?: number;
  containers?: Container[];
}

function DiskPicker({
  free,
  chosen,
  setChosen,
  single,
}: {
  free: Disk[];
  chosen: string[];
  setChosen: (c: string[]) => void;
  single?: boolean;
}): JSX.Element {
  if (!free.length) return <p className="muted">{t("schijfbeheer.change.noFreeDisks")}</p>;
  return (
    <fieldset>
      <legend>{t("schijfbeheer.change.disks")}</legend>
      {free.map((d) => {
        const p = diskPath(d);
        return (
          <label key={p} className="check" data-free-disk={p}>
            <input
              type={single ? "radio" : "checkbox"}
              name="zfs-disk"
              checked={chosen.includes(p)}
              onChange={(e) =>
                setChosen(single ? [p] : e.target.checked ? [...chosen, p] : chosen.filter((x) => x !== p))
              }
            />{" "}
            <code>{d.devpath}</code> {d.model} {d.size !== null ? `· ${fmt.bytes(d.size)}` : ""}{" "}
            {d.serial && <span className="muted">· {d.serial}</span>}
          </label>
        );
      })}
    </fieldset>
  );
}

function AskForm({ ask, free, onPlan }: { ask: ZfsAsk; free: Disk[]; onPlan: (p: Params) => void }): JSX.Element {
  const [chosen, setChosen] = useState<string[]>([]);
  const [layout, setLayout] = useState<ZfsLayout>("mirror");
  const [name, setName] = useState(ask.action === "snapshot_create" ? `manual-${stamp()}` : "");
  const [recursive, setRecursive] = useState(false);
  const [props, setProps] = useState<Record<string, string>>(
    (): Record<string, string> =>
      ask.dataset
        ? {
            compression: ask.dataset.compression,
            recordsize: ask.dataset.recordsize,
            atime: ask.dataset.atime,
            sync: ask.dataset.sync,
            quota: ask.dataset.quota ? `${Math.round(ask.dataset.quota / 1024 ** 3)}G` : "none",
          }
        : {},
  );
  const [gib, setGib] = useState(String(Math.round((ask.arc ?? 0) / 1024 ** 3)));
  const cts = ask.containers ?? [];
  const [vmid, setVmid] = useState(cts[0]?.vmid ?? 0);
  const [ctPath, setCtPath] = useState(
    ask.dataset ? `/mnt/${ask.dataset.name.slice(ask.dataset.name.lastIndexOf("/") + 1)}` : "",
  );
  const [readOnly, setReadOnly] = useState(true);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const p: Params = { ...ask.params };
    switch (ask.form) {
      case "layout":
        if (!layoutFits(layout, chosen.length)) return;
        Object.assign(p, { layout: layout === "single" ? "" : layout, devices: chosen });
        break;
      case "disks":
        Object.assign(p, { devices: chosen });
        break;
      case "disk":
        Object.assign(p, { new_device: chosen[0] ?? "" });
        break;
      case "snapshot":
        Object.assign(p, { name, recursive });
        break;
      case "dataset_create":
        Object.assign(p, { dataset: `${String(ask.params.dataset)}/${name}`, props: pick(props) });
        break;
      case "dataset_set": {
        const before = ask.dataset;
        const changed = Object.fromEntries(
          Object.entries(pick(props)).filter(([k, v]) => !before || String(before[k as keyof ZfsDataset]) !== v),
        );
        if (before && changed.quota === (before.quota ? `${Math.round(before.quota / 1024 ** 3)}G` : "none")) {
          delete changed.quota;
        }
        Object.assign(p, { props: changed });
        break;
      }
      case "arc":
        Object.assign(p, { bytes: Math.max(0, Math.round(Number(gib) * 1024 ** 3)) });
        break;
      case "import":
        if (name.trim()) Object.assign(p, { new_name: name.trim() });
        break;
      case "bind":
        if (!vmid) return;
        Object.assign(p, { vmid, ct_path: ctPath.trim(), read_only: readOnly });
        break;
    }
    onPlan(p);
  };
  const propFields = (
    <>
      {Object.entries(PROPS).map(([key, values]) => (
        <Field key={key} label={t(`schijfbeheer.zfs.props.${key}` as MessageKey)}>
          {(c) =>
            values ? (
              <select {...c} value={props[key] ?? ""} onChange={(e) => setProps({ ...props, [key]: e.target.value })}>
                <option value="">{t("schijfbeheer.zfs.inherit")}</option>
                {values.map((v) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            ) : (
              <input
                {...c}
                value={props[key] ?? ""}
                placeholder={t("schijfbeheer.zfs.quotaHint")}
                onChange={(e) => setProps({ ...props, [key]: e.target.value })}
              />
            )
          }
        </Field>
      ))}
    </>
  );
  return (
    <form id="schijf-change-form" className="stack" onSubmit={submit}>
      {ask.form === "layout" && (
        <>
          <Field label={t("schijfbeheer.change.raid")} hint={t("schijfbeheer.zfs.addHint")}>
            {(c) => (
              <select {...c} value={layout} onChange={(e) => setLayout(e.target.value as ZfsLayout)}>
                {LAYOUTS.map((l) => (
                  <option key={l} value={l}>
                    {l}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <DiskPicker free={free} chosen={chosen} setChosen={setChosen} />
        </>
      )}
      {ask.form === "disks" && <DiskPicker free={free} chosen={chosen} setChosen={setChosen} />}
      {ask.form === "disk" && <DiskPicker free={free} chosen={chosen} setChosen={setChosen} single />}
      {ask.form === "snapshot" && (
        <>
          <Field label={t("schijfbeheer.zfs.snapshotName")}>
            {(c) => <input {...c} required value={name} onChange={(e) => setName(e.target.value)} data-autofocus />}
          </Field>
          <label className="check">
            <input type="checkbox" checked={recursive} onChange={(e) => setRecursive(e.target.checked)} />{" "}
            {t("schijfbeheer.zfs.recursive")}
          </label>
        </>
      )}
      {ask.form === "dataset_create" && (
        <>
          <Field label={t("schijfbeheer.zfs.datasetName", { parent: String(ask.params.dataset) })}>
            {(c) => <input {...c} required value={name} onChange={(e) => setName(e.target.value)} data-autofocus />}
          </Field>
          {propFields}
        </>
      )}
      {ask.form === "dataset_set" && propFields}
      {ask.form === "import" && (
        <Field label={t("schijfbeheer.zfs.newName")} hint={t("schijfbeheer.zfs.newNameHint")}>
          {(c) => <input {...c} value={name} onChange={(e) => setName(e.target.value)} data-autofocus />}
        </Field>
      )}
      {ask.form === "bind" &&
        (cts.length === 0 ? (
          <p className="muted">{t("schijfbeheer.zfs.noContainers")}</p>
        ) : (
          <>
            <Field label={t("schijfbeheer.zfs.container")}>
              {(c) => (
                <select {...c} value={vmid} onChange={(e) => setVmid(Number(e.target.value))}>
                  {cts.map((ct) => (
                    <option key={ct.vmid} value={ct.vmid}>
                      {t("schijfbeheer.containers.ct", { vmid: String(ct.vmid), name: ct.name })}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label={t("schijfbeheer.zfs.ctPath")} hint={t("schijfbeheer.zfs.ctPathHint")}>
              {(c) => (
                <input
                  {...c}
                  required
                  pattern="/.+"
                  value={ctPath}
                  onChange={(e) => setCtPath(e.target.value)}
                  data-autofocus
                />
              )}
            </Field>
            <label className="check">
              <input type="checkbox" checked={readOnly} onChange={(e) => setReadOnly(e.target.checked)} />{" "}
              {t("schijfbeheer.zfs.readOnly")}
            </label>
          </>
        ))}
      {ask.form === "arc" && (
        <Field label={t("schijfbeheer.zfs.arcGib")} hint={t("schijfbeheer.zfs.arcHint")}>
          {(c) => (
            <input
              {...c}
              type="number"
              min={0}
              step={1}
              required
              value={gib}
              onChange={(e) => setGib(e.target.value)}
            />
          )}
        </Field>
      )}
    </form>
  );
}

function pick(p: Record<string, string>): Record<string, string> {
  return Object.fromEntries(Object.entries(p).filter(([, v]) => v !== ""));
}

function stamp(): string {
  const d = new Date();
  const two = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}${two(d.getMonth() + 1)}${two(d.getDate())}-${two(d.getHours())}${two(d.getMinutes())}`;
}

export function ZfsDialog({
  node,
  ask,
  free,
  onClose,
  onDone,
}: {
  node: string;
  ask: ZfsAsk;
  free: Disk[];
  onClose: () => void;
  onDone: () => void;
}): JSX.Element {
  const [plan, setPlan] = useState<PlanOut | null>(null);
  const [confirm, setConfirm] = useState<string[]>([]);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const makePlan = useCallback(
    async (params: Params) => {
      setBusy(true);
      setError(null);
      try {
        setPlan(
          await api.request<PlanOut>("POST", `${API}/zfs/nodes/${encodeURIComponent(node)}/plan`, {
            action: ask.action,
            params,
          }),
        );
        setConfirm([]);
      } catch (e) {
        setError(e);
      } finally {
        setBusy(false);
      }
    },
    [node, ask.action],
  );

  // Nothing to ask: straight to the dry run
  useEffect(() => {
    if (!ask.form) void makePlan(ask.params);
  }, [ask, makePlan]);

  const run = async () => {
    if (!plan) return;
    setBusy(true);
    setError(null);
    try {
      await api.request("POST", `${API}/apply`, { plan: plan.plan, confirm, password });
      toast(t("schijfbeheer.change.done"));
      onDone();
      onClose();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
      setPassword("");
    }
  };

  return (
    <Dialog
      title={ask.title}
      onClose={onClose}
      actions={
        <>
          {plan && ask.form && (
            <Button onClick={() => setPlan(null)} disabled={busy}>
              {t("schijfbeheer.change.back")}
            </Button>
          )}
          <Button onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          {plan ? (
            <Button type="submit" form="schijf-change-run" variant="danger" busy={busy}>
              {t("schijfbeheer.change.run")}
            </Button>
          ) : (
            ask.form && (
              <Button type="submit" form="schijf-change-form" variant="primary" busy={busy}>
                {t("schijfbeheer.change.plan")}
              </Button>
            )
          )}
        </>
      }
    >
      {plan ? (
        <Review
          plan={plan}
          confirm={confirm}
          setConfirm={setConfirm}
          password={password}
          setPassword={setPassword}
          onRun={() => void run()}
        />
      ) : ask.form ? (
        <AskForm ask={ask} free={free} onPlan={(p) => void makePlan(p)} />
      ) : (
        !error && <p>{t("common.loading")}</p>
      )}
      {error !== null && (
        <p role="alert" className="schijf-problem">
          {errorText(error)}
        </p>
      )}
    </Dialog>
  );
}

function Schedules({ node, datasets, writes }: { node: string; datasets: ZfsDataset[]; writes: boolean }): JSX.Element {
  const [list, setList] = useState<Schedule[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState({ dataset: datasets[0]?.name ?? "", every: "daily", keep: "14", recursive: false });
  const [password, setPassword] = useState("");
  const load = useCallback(async () => {
    try {
      const r = await api.request<{ schedules: Schedule[] }>("GET", `${API}/snapshot-schedules`);
      setList(r.schedules.filter((s) => s.node === node));
    } catch (e) {
      setError(e);
    }
  }, [node]);
  useEffect(() => {
    void load();
  }, [load]);
  const add = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await api.request("POST", `${API}/snapshot-schedules`, {
        node,
        dataset: form.dataset,
        every: form.every,
        keep: Number(form.keep),
        recursive: form.recursive,
        password,
      });
      setAdding(false);
      await load();
    } catch (err) {
      setError(err);
    } finally {
      setPassword("");
    }
  };
  const remove = async (id: string) => {
    try {
      await api.request("DELETE", `${API}/snapshot-schedules/${encodeURIComponent(id)}`);
      await load();
    } catch (e) {
      setError(e);
    }
  };
  return (
    <div data-schijf="schedules">
      <h4>{t("schijfbeheer.zfs.schedules")}</h4>
      {list.length === 0 && <p className="muted">{t("schijfbeheer.zfs.noSchedules")}</p>}
      <ul className="schijf-problems">
        {list.map((s) => (
          <li key={s.id} data-schedule={s.id}>
            <code>{s.dataset}</code> · {t(`schijfbeheer.zfs.every.${s.every}` as MessageKey)} ·{" "}
            {t("schijfbeheer.zfs.keep", { keep: String(s.keep) })}
            {s.recursive && ` · ${t("schijfbeheer.zfs.recursiveShort")}`} ·{" "}
            <span className="muted">
              {s.last_run
                ? t("schijfbeheer.zfs.lastRun", { when: fmt.relative(s.last_run) })
                : t("schijfbeheer.zfs.neverRun")}
            </span>
            {s.last_error && <span className="schijf-problem"> · {s.last_error}</span>}{" "}
            {writes && (
              <Button variant="link" onClick={() => void remove(s.id)}>
                {t("schijfbeheer.zfs.removeSchedule")}
              </Button>
            )}
          </li>
        ))}
      </ul>
      {writes && !adding && datasets.length > 0 && (
        <Button onClick={() => setAdding(true)}>{t("schijfbeheer.zfs.addSchedule")}</Button>
      )}
      {adding && (
        <form className="stack" onSubmit={(e) => void add(e)}>
          <Field label={t("schijfbeheer.zfs.dataset")}>
            {(c) => (
              <select {...c} value={form.dataset} onChange={(e) => setForm({ ...form, dataset: e.target.value })}>
                {datasets.map((d) => (
                  <option key={d.name} value={d.name}>
                    {d.name}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label={t("schijfbeheer.zfs.frequency")}>
            {(c) => (
              <select {...c} value={form.every} onChange={(e) => setForm({ ...form, every: e.target.value })}>
                {(["hourly", "daily", "weekly"] as const).map((x) => (
                  <option key={x} value={x}>
                    {t(`schijfbeheer.zfs.every.${x}`)}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label={t("schijfbeheer.zfs.keepLabel")} hint={t("schijfbeheer.zfs.keepHint")}>
            {(c) => (
              <input
                {...c}
                type="number"
                min={1}
                max={1000}
                required
                value={form.keep}
                onChange={(e) => setForm({ ...form, keep: e.target.value })}
              />
            )}
          </Field>
          <label className="check">
            <input
              type="checkbox"
              checked={form.recursive}
              onChange={(e) => setForm({ ...form, recursive: e.target.checked })}
            />{" "}
            {t("schijfbeheer.zfs.recursive")}
          </label>
          <Field label={t("schijfbeheer.change.password")}>
            {(c) => (
              <input
                {...c}
                type="password"
                required
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            )}
          </Field>
          <p className="schijf-actions">
            <Button type="submit" variant="primary">
              {t("schijfbeheer.zfs.saveSchedule")}
            </Button>
            <Button onClick={() => setAdding(false)}>{t("common.cancel")}</Button>
          </p>
        </form>
      )}
      {error !== null && (
        <p role="alert" className="schijf-problem">
          {errorText(error)}
        </p>
      )}
    </div>
  );
}

const CLASSES = ["data", "log", "cache", "spare", "special", "dedup"];

/** ZFS of one node through ClusterForge. Loads only on request (it runs a script on the host). */
export function ZfsSection({
  node,
  disks,
  containers,
  writes,
}: {
  node: string;
  disks: Disk[];
  containers: Container[];
  writes: boolean;
}): JSX.Element {
  const [open, setOpen] = useState(false);
  const [st, setSt] = useState<ZfsState | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState<ZfsAsk | null>(null);
  const free = disks.filter((d) => d.free);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      setSt(await api.request<ZfsState>("GET", `${API}/zfs/nodes/${encodeURIComponent(node)}`));
      setError(null);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }, [node]);

  if (!open) {
    return (
      <p className="schijf-actions">
        <Button
          onClick={() => {
            setOpen(true);
            void load();
          }}
        >
          {t("schijfbeheer.zfs.show")}
        </Button>
        <span className="muted">{t("schijfbeheer.zfs.showHint")}</span>
      </p>
    );
  }
  const a = (action: string, title: string, params: Params, extra: Partial<ZfsAsk> = {}) =>
    writes ? () => setAsk({ action, title, params, ...extra }) : undefined;
  const btn = (label: string, onClick: (() => void) | undefined, variant?: "link") =>
    onClick && (
      <Button variant={variant} onClick={onClick}>
        {label}
      </Button>
    );
  const snaps = st ? [...st.snapshots].sort((x, y) => y.created - x.created) : [];
  const hitRate = st && st.arc.hits + st.arc.misses > 0 ? st.arc.hits / (st.arc.hits + st.arc.misses) : null;
  return (
    <div className="schijf-zfs" data-schijf="zfs">
      <h3>
        {t("schijfbeheer.zfs.title")}{" "}
        <Button variant="link" onClick={() => void load()} disabled={busy}>
          {t("schijfbeheer.refresh")}
        </Button>
      </h3>
      {busy && !st && <p>{t("common.loading")}</p>}
      {error !== null && (
        <p role="alert" className="schijf-problem">
          {errorText(error)}
        </p>
      )}
      {st && !st.zfs && <p className="muted">{t("schijfbeheer.zfs.none")}</p>}
      {st?.zfs && (
        <>
          {st.pools.map((p) => (
            <section key={p.name} className="schijf-zfs-pool" data-zfs-pool={p.name}>
              <h4>
                {p.name} <span className="muted">· {p.layout || t("schijfbeheer.zfs.stripe")}</span>{" "}
                {p.scrubbing && <span className="badge degraded">{t("schijfbeheer.pool.scrubbing")}</span>}
              </h4>
              <p className="schijf-actions">
                {p.scrubbing
                  ? btn(
                      t("schijfbeheer.zfs.scrubStop"),
                      a("scrub_stop", t("schijfbeheer.zfs.scrubStop"), { pool: p.name }),
                    )
                  : btn(
                      t("schijfbeheer.zfs.scrubStart"),
                      a("scrub_start", t("schijfbeheer.zfs.scrubStart"), { pool: p.name }),
                    )}
                {btn(
                  t("schijfbeheer.zfs.addVdev"),
                  a(
                    "pool_add",
                    t("schijfbeheer.zfs.addVdevTitle", { pool: p.name }),
                    { pool: p.name },
                    { form: "layout" },
                  ),
                )}
                {btn(
                  t("schijfbeheer.zfs.addLog"),
                  a("pool_add_log", t("schijfbeheer.zfs.addLog"), { pool: p.name }, { form: "disks" }),
                )}
                {btn(
                  t("schijfbeheer.zfs.addCache"),
                  a("pool_add_cache", t("schijfbeheer.zfs.addCache"), { pool: p.name }, { form: "disks" }),
                )}
                {btn(
                  t("schijfbeheer.zfs.addSpecial"),
                  a("pool_add_special", t("schijfbeheer.zfs.addSpecial"), { pool: p.name }, { form: "disks" }),
                )}
                {(["autoexpand", "autotrim"] as const).map((prop) =>
                  btn(
                    t(`schijfbeheer.zfs.${prop}`, {
                      state: p[prop] ? t("schijfbeheer.zfs.on") : t("schijfbeheer.zfs.off"),
                    }),
                    a("pool_set", `${prop} ${p.name}`, { pool: p.name, prop, value: p[prop] ? "off" : "on" }),
                  ),
                )}
              </p>
              {!st.devices_known && <p className="muted">{t("schijfbeheer.zfs.oldZfs")}</p>}
              {p.devices.length > 0 && (
                <div className="table-wrap">
                  <table data-schijf="zfs-devices">
                    <thead>
                      <tr>
                        <th>{t("schijfbeheer.pool.device")}</th>
                        <th>{t("schijfbeheer.zfs.class")}</th>
                        <th>{t("schijfbeheer.zfs.vdev")}</th>
                        <th>{t("schijfbeheer.pool.state")}</th>
                        {writes && <th />}
                      </tr>
                    </thead>
                    <tbody>
                      {p.devices.map((d) => (
                        <tr key={d.path} data-zfs-device={d.path}>
                          <td>
                            <code>{d.path}</code>
                          </td>
                          <td>
                            {CLASSES.includes(d.class)
                              ? t(`schijfbeheer.zfs.classes.${d.class}` as MessageKey)
                              : d.class}
                          </td>
                          <td>{d.parent || "–"}</td>
                          <td>{d.state}</td>
                          {writes && (
                            <td className="actions">
                              {d.class === "data" &&
                                (d.parent === "" || d.parent.startsWith("mirror")) &&
                                btn(
                                  t("schijfbeheer.zfs.attach"),
                                  a(
                                    "pool_attach",
                                    t("schijfbeheer.zfs.attach"),
                                    { pool: p.name, device: d.path },
                                    { form: "disk" },
                                  ),
                                  "link",
                                )}
                              {btn(
                                t("schijfbeheer.zfs.replace"),
                                a(
                                  "pool_replace",
                                  t("schijfbeheer.zfs.replace"),
                                  { pool: p.name, device: d.path },
                                  { form: "disk" },
                                ),
                                "link",
                              )}
                              {d.class === "data" &&
                                btn(
                                  t("schijfbeheer.zfs.expand"),
                                  a("pool_expand", t("schijfbeheer.zfs.expand"), { pool: p.name, device: d.path }),
                                  "link",
                                )}
                              {["log", "cache", "spare"].includes(d.class) &&
                                btn(
                                  t("schijfbeheer.zfs.remove"),
                                  a("pool_remove", t("schijfbeheer.zfs.remove"), { pool: p.name, device: d.path }),
                                  "link",
                                )}
                            </td>
                          )}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          ))}
          <h4>{t("schijfbeheer.zfs.datasets")}</h4>
          <div className="table-wrap">
            <table data-schijf="zfs-datasets">
              <thead>
                <tr>
                  <th>{t("schijfbeheer.zfs.dataset")}</th>
                  <th>{t("schijfbeheer.zfs.used")}</th>
                  <th>{t("schijfbeheer.zfs.avail")}</th>
                  <th>{t("schijfbeheer.zfs.props.compression")}</th>
                  <th>{t("schijfbeheer.zfs.props.recordsize")}</th>
                  <th>{t("schijfbeheer.zfs.props.sync")}</th>
                  <th>{t("schijfbeheer.zfs.props.quota")}</th>
                  {writes && <th />}
                </tr>
              </thead>
              <tbody>
                {st.datasets.map((d) => (
                  <tr key={d.name} data-dataset={d.name}>
                    <td>
                      <code>{d.name}</code>
                      <span className="muted"> · {d.compressratio}</span>
                    </td>
                    <td>{fmt.bytes(d.used)}</td>
                    <td>{fmt.bytes(d.avail)}</td>
                    <td>{d.compression}</td>
                    <td>{d.recordsize}</td>
                    <td>{d.sync}</td>
                    <td>{d.quota ? fmt.bytes(d.quota) : "–"}</td>
                    {writes && (
                      <td className="actions">
                        {btn(
                          t("schijfbeheer.zfs.snapshotNow"),
                          a(
                            "snapshot_create",
                            t("schijfbeheer.zfs.snapshotNow"),
                            { dataset: d.name },
                            { form: "snapshot" },
                          ),
                          "link",
                        )}
                        {d.type === "filesystem" &&
                          btn(
                            t("schijfbeheer.zfs.newDataset"),
                            a(
                              "dataset_create",
                              t("schijfbeheer.zfs.newDataset"),
                              { dataset: d.name },
                              { form: "dataset_create" },
                            ),
                            "link",
                          )}
                        {d.type === "filesystem" &&
                          d.mountpoint.startsWith("/") &&
                          d.mountpoint !== "/" &&
                          btn(
                            t("schijfbeheer.zfs.bind"),
                            a(
                              "ct_bind_mount",
                              t("schijfbeheer.zfs.bindTitle", { dataset: d.name }),
                              { dataset: d.name },
                              { form: "bind", dataset: d, containers },
                            ),
                            "link",
                          )}
                        {btn(
                          t("schijfbeheer.zfs.properties"),
                          a(
                            "dataset_set",
                            t("schijfbeheer.zfs.properties"),
                            { dataset: d.name },
                            { form: "dataset_set", dataset: d },
                          ),
                          "link",
                        )}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <h4>
            {t("schijfbeheer.zfs.snapshots", { count: String(st.snapshots.length) })}
            {st.truncated && <span className="muted"> · {t("schijfbeheer.zfs.truncated")}</span>}
          </h4>
          {snaps.length === 0 ? (
            <p className="muted">{t("schijfbeheer.none")}</p>
          ) : (
            <ul className="schijf-problems" data-schijf="zfs-snapshots">
              {snaps.slice(0, 50).map((s) => (
                <li key={s.name}>
                  <code>{s.name}</code>{" "}
                  <span className="muted">
                    · {fmt.date(new Date(s.created * 1000).toISOString())} · {fmt.bytes(s.used)}
                  </span>{" "}
                  {btn(
                    t("schijfbeheer.zfs.remove"),
                    a("snapshot_destroy", t("schijfbeheer.zfs.destroySnapshot"), { snapshot: s.name }),
                    "link",
                  )}
                </li>
              ))}
            </ul>
          )}
          <Schedules node={node} datasets={st.datasets.filter((d) => d.type === "filesystem")} writes={writes} />
          <h4>{t("schijfbeheer.zfs.arc")}</h4>
          <p data-schijf="arc">
            {t("schijfbeheer.zfs.arcNow", {
              size: fmt.bytes(st.arc.size),
              max: fmt.bytes(st.arc.c_max),
              mem: fmt.bytes(st.mem_total),
            })}
            {hitRate !== null && ` · ${t("schijfbeheer.zfs.hitRate", { rate: fmt.percent(hitRate) })}`}{" "}
            {btn(
              t("schijfbeheer.zfs.arcSet"),
              a("arc_max", t("schijfbeheer.zfs.arcSet"), {}, { form: "arc", arc: st.arc.max }),
              "link",
            )}
          </p>
          <p className="muted">{t("schijfbeheer.zfs.ramCache")}</p>
          <h4>{t("schijfbeheer.zfs.importTitle")}</h4>
          <p className="muted">{t("schijfbeheer.zfs.importHint")}</p>
          {(st.importable ?? []).length === 0 ? (
            <p className="muted">{t("schijfbeheer.zfs.noImportable")}</p>
          ) : (
            <ul className="schijf-problems" data-schijf="zfs-importable">
              {(st.importable ?? []).map((p) => (
                <li key={`${p.name}-${p.id}`} data-importable={p.name}>
                  <code>{p.name}</code> <span className="muted">· {p.id} · {p.state}</span>{" "}
                  {p.other_system ? (
                    <span className="schijf-problem">{t("schijfbeheer.zfs.notExported")}</span>
                  ) : (
                    btn(
                      t("schijfbeheer.zfs.importPool"),
                      a(
                        "pool_import",
                        t("schijfbeheer.zfs.importTitleOf", { pool: p.name }),
                        { pool: p.name, id: p.id },
                        { form: "import" },
                      ),
                      "link",
                    )
                  )}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {ask && <ZfsDialog node={node} ask={ask} free={free} onClose={() => setAsk(null)} onDone={() => void load()} />}
    </div>
  );
}
