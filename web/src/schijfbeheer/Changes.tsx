// Admin → Disk management, phase B (plugin option "Allow changes"; app/schijfbeheer/changes.py).
// Every change goes in two steps in one dialog: a form, then the dry run from the server (the
// exact command, what can't be undone) with the confirmation to type and the admin's password.
// Nothing changes before "Run".

import { type FormEvent, type JSX, useState } from "react";
import { api } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";
import { mountStorages, RAID_MIN, type RaidLevel, raidFits, warningText } from "./format";
import type { Container, Disk, Mount, Storage } from "./SchijfbeheerTab";

const API = "/api/v1/schijfbeheer";

export type ChangeRequest =
  | { kind: "mount"; node: string; ct: Container; storages: Storage[] }
  | { kind: "grow"; node: string; ct: Container; mount: Mount }
  | { kind: "pool"; node: string; disks: Disk[] };

export interface PlanOut {
  kind: string;
  node: string;
  command: string;
  confirm_labels: string[];
  summary: Record<string, unknown>;
  warnings: string[];
  plan: string;
  expires_in: number;
}

export interface ApplyOut {
  ok: boolean;
  kind: string;
  command: string;
  done: boolean;
  upid: string | null;
  restart_needed: boolean;
}

function title(req: ChangeRequest): string {
  if (req.kind === "mount") return t("schijfbeheer.change.mountTitle", { vmid: String(req.ct.vmid) });
  if (req.kind === "grow") return t("schijfbeheer.change.growTitle", { key: req.mount.key, vmid: String(req.ct.vmid) });
  return t("schijfbeheer.change.poolTitle", { node: req.node });
}

function MountForm({ req, onPlan }: { req: Extract<ChangeRequest, { kind: "mount" }>; onPlan: (b: object) => void }) {
  const storages = mountStorages(req.storages);
  const [storage, setStorage] = useState(storages[0]?.storage ?? "");
  const [size, setSize] = useState("100");
  const [path, setPath] = useState("/mnt/data");
  const [backup, setBackup] = useState(false);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    onPlan({ node: req.node, vmid: req.ct.vmid, storage, size_gib: Number(size), path, backup });
  };
  if (!storages.length) return <p className="muted">{t("schijfbeheer.change.noStorage")}</p>;
  return (
    <form id="schijf-change-form" className="stack" onSubmit={submit}>
      <Field label={t("schijfbeheer.change.storage")}>
        {(c) => (
          <select {...c} value={storage} onChange={(e) => setStorage(e.target.value)}>
            {storages.map((s) => (
              <option key={s.storage} value={s.storage}>
                {s.storage}
                {s.avail !== null ? ` (${t("schijfbeheer.change.avail", { size: fmt.bytes(s.avail) })})` : ""}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label={t("schijfbeheer.change.sizeGib")}>
        {(c) => (
          <input
            {...c}
            type="number"
            min={1}
            required
            value={size}
            onChange={(e) => setSize(e.target.value)}
            data-autofocus
          />
        )}
      </Field>
      <Field label={t("schijfbeheer.change.path")} hint={t("schijfbeheer.change.pathHint")}>
        {(c) => <input {...c} required pattern="/.+" value={path} onChange={(e) => setPath(e.target.value)} />}
      </Field>
      <label className="check">
        <input type="checkbox" checked={backup} onChange={(e) => setBackup(e.target.checked)} />{" "}
        {t("schijfbeheer.change.backup")}
      </label>
    </form>
  );
}

function GrowForm({ req, onPlan }: { req: Extract<ChangeRequest, { kind: "grow" }>; onPlan: (b: object) => void }) {
  const [add, setAdd] = useState("50");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    onPlan({ node: req.node, vmid: req.ct.vmid, key: req.mount.key, add_gib: Number(add) });
  };
  return (
    <form id="schijf-change-form" className="stack" onSubmit={submit}>
      <p>
        {t("schijfbeheer.change.growNow", {
          path: req.mount.path || req.mount.key,
          size: req.mount.size_bytes === null ? req.mount.size || "–" : fmt.bytes(req.mount.size_bytes),
        })}
      </p>
      <Field label={t("schijfbeheer.change.addGib")}>
        {(c) => (
          <input
            {...c}
            type="number"
            min={1}
            required
            value={add}
            onChange={(e) => setAdd(e.target.value)}
            data-autofocus
          />
        )}
      </Field>
    </form>
  );
}

function PoolForm({ req, onPlan }: { req: Extract<ChangeRequest, { kind: "pool" }>; onPlan: (b: object) => void }) {
  const free = req.disks.filter((d) => d.free);
  const [name, setName] = useState("");
  const [level, setLevel] = useState<RaidLevel>(free.length >= 2 ? "mirror" : "single");
  const [chosen, setChosen] = useState<string[]>([]);
  const [ashift, setAshift] = useState("12");
  const [compression, setCompression] = useState("lz4");
  const [addStorage, setAddStorage] = useState(true);
  const fits = raidFits(level, chosen.length);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!fits) return;
    onPlan({
      node: req.node,
      name,
      devices: chosen,
      raidlevel: level,
      ashift: Number(ashift),
      compression,
      add_storage: addStorage,
    });
  };
  if (!free.length) return <p className="muted">{t("schijfbeheer.change.noFreeDisks")}</p>;
  return (
    <form id="schijf-change-form" className="stack" onSubmit={submit}>
      <Field label={t("schijfbeheer.change.poolName")} hint={t("schijfbeheer.change.poolNameHint")}>
        {(c) => (
          <input
            {...c}
            required
            pattern="[A-Za-z][A-Za-z0-9_.:\-]{0,62}"
            value={name}
            onChange={(e) => setName(e.target.value)}
            data-autofocus
          />
        )}
      </Field>
      <Field label={t("schijfbeheer.change.raid")} hint={t("schijfbeheer.change.raidHint")}>
        {(c) => (
          <select {...c} value={level} onChange={(e) => setLevel(e.target.value as RaidLevel)}>
            {(Object.keys(RAID_MIN) as RaidLevel[]).map((l) => (
              <option key={l} value={l}>
                {t("schijfbeheer.change.raidOption", { level: l, count: String(RAID_MIN[l]) })}
              </option>
            ))}
          </select>
        )}
      </Field>
      <fieldset>
        <legend>{t("schijfbeheer.change.disks")}</legend>
        {free.map((d) => (
          <label key={d.devpath} className="check" data-free-disk={d.devpath}>
            <input
              type="checkbox"
              checked={chosen.includes(d.devpath)}
              onChange={(e) =>
                setChosen(e.target.checked ? [...chosen, d.devpath] : chosen.filter((x) => x !== d.devpath))
              }
            />{" "}
            <code>{d.devpath}</code> {d.model} {d.size !== null ? `· ${fmt.bytes(d.size)}` : ""}{" "}
            {d.serial && <span className="muted">· {d.serial}</span>}
          </label>
        ))}
      </fieldset>
      {!fits && chosen.length > 0 && (
        <p className="schijf-problem">
          {t("schijfbeheer.change.raidNeeds", { level, count: String(RAID_MIN[level]) })}
        </p>
      )}
      <Field label="ashift" hint={t("schijfbeheer.change.ashiftHint")}>
        {(c) => (
          <input
            {...c}
            type="number"
            min={9}
            max={16}
            required
            value={ashift}
            onChange={(e) => setAshift(e.target.value)}
          />
        )}
      </Field>
      <Field label={t("schijfbeheer.change.compression")}>
        {(c) => (
          <select {...c} value={compression} onChange={(e) => setCompression(e.target.value)}>
            {["lz4", "zstd", "on", "off", "gzip"].map((x) => (
              <option key={x} value={x}>
                {x}
              </option>
            ))}
          </select>
        )}
      </Field>
      <label className="check">
        <input type="checkbox" checked={addStorage} onChange={(e) => setAddStorage(e.target.checked)} />{" "}
        {t("schijfbeheer.change.addStorage")}
      </label>
    </form>
  );
}

export function Review({
  plan,
  confirm,
  setConfirm,
  password,
  setPassword,
  onRun,
}: {
  plan: PlanOut;
  confirm: string[];
  setConfirm: (c: string[]) => void;
  password: string;
  setPassword: (p: string) => void;
  onRun: () => void;
}): JSX.Element {
  return (
    <form
      id="schijf-change-run"
      className="stack"
      data-schijf="plan"
      onSubmit={(e) => {
        e.preventDefault();
        onRun();
      }}
    >
      <p>{t("schijfbeheer.change.dryRun")}</p>
      <pre className="schijf-commands" data-schijf="command">
        {plan.command}
      </pre>
      {plan.warnings.length > 0 && (
        <ul className="schijf-warnings">
          {plan.warnings.map((w) => (
            <li key={w} data-warning={w}>
              {warningText(w)}
            </li>
          ))}
        </ul>
      )}
      <p>
        <strong>{t("schijfbeheer.change.typeToConfirm")}</strong>
      </p>
      {plan.confirm_labels.map((label, i) => (
        <Field
          key={label}
          label={
            plan.kind === "pool"
              ? t("schijfbeheer.change.typeSerial", { disk: label })
              : plan.kind === "zfs"
                ? t("schijfbeheer.change.typeName", { name: label })
                : t("schijfbeheer.change.typeCt", { ct: label })
          }
        >
          {(c) => (
            <input
              {...c}
              required
              autoComplete="off"
              spellCheck={false}
              value={confirm[i] ?? ""}
              onChange={(e) => {
                const next = [...confirm];
                next[i] = e.target.value;
                setConfirm(next);
              }}
              data-autofocus={i === 0 ? true : undefined}
            />
          )}
        </Field>
      ))}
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
      <p className="muted">{t("schijfbeheer.change.expires", { minutes: String(Math.round(plan.expires_in / 60)) })}</p>
    </form>
  );
}

export function ChangeDialog({
  req,
  onClose,
  onDone,
}: {
  req: ChangeRequest;
  onClose: () => void;
  onDone: () => void;
}): JSX.Element {
  const [plan, setPlan] = useState<PlanOut | null>(null);
  const [confirm, setConfirm] = useState<string[]>([]);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const makePlan = async (body: object) => {
    setBusy(true);
    setError(null);
    try {
      setPlan(await api.request<PlanOut>("POST", `${API}/plan/${req.kind}`, body));
      setConfirm([]);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  const run = async () => {
    if (!plan) return;
    setBusy(true);
    setError(null);
    try {
      const r = await api.request<ApplyOut>("POST", `${API}/apply`, { plan: plan.plan, confirm, password });
      toast(
        !r.done
          ? t("schijfbeheer.change.running")
          : r.restart_needed
            ? t("schijfbeheer.change.doneRestart")
            : t("schijfbeheer.change.done"),
      );
      onDone();
      onClose();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
      setPassword("");
    }
  };

  const formFor = () => {
    if (req.kind === "mount") return <MountForm req={req} onPlan={(b) => void makePlan(b)} />;
    if (req.kind === "grow") return <GrowForm req={req} onPlan={(b) => void makePlan(b)} />;
    return <PoolForm req={req} onPlan={(b) => void makePlan(b)} />;
  };

  return (
    <Dialog
      title={title(req)}
      onClose={onClose}
      actions={
        <>
          {plan && (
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
            <Button type="submit" form="schijf-change-form" variant="primary" busy={busy}>
              {t("schijfbeheer.change.plan")}
            </Button>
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
      ) : (
        formFor()
      )}
      {error !== null && (
        <p role="alert" className="schijf-problem">
          {errorText(error)}
        </p>
      )}
    </Dialog>
  );
}
