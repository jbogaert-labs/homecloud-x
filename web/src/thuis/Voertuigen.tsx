// Voertuigen (plugin thuis-voertuigen, docs/thuis.md): het planbord (/thuis/voertuigen/planning),
// de onderdelen in voorraad (/thuis/voertuigen/onderdelen), een onderdeel op een beurt boeken en
// het rapport van één voertuig (om af te drukken, of als CSV).

import { type FormEvent, type JSX, useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { errorText, fmt, type MessageKey, t } from "../i18n";
import { Link } from "../links";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Dialog } from "../ui/Dialog";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { choiceLabel, dateText, type FieldDef, formData, formValues, type Item, label, type LogEntry, logLabel, logText, money, SECTIONS, show, today } from "./api";
import { FieldInput } from "./FieldInput";

const V = SECTIONS.voertuigen.api;
const PLAN = "/api/v1/thuis/voertuigplan";
export const STATES = ["gepland", "bezig", "testen"] as const;
/** Op deze logs kun je onderdelen boeken */
export const PART_LOGS = ["onderhoud", "herstelling", "upgrade"];

type PlanItem = Item & { vehicle: string | null };

const f = (key: string, type: FieldDef["type"] = "text", extra: Partial<FieldDef> = {}): FieldDef => ({ key, type, ...extra });
const TASK_FIELDS = [
  f("soort", "choice", { choices: "klus" }),
  f("prioriteit", "choice", { choices: "prioriteit" }),
  f("status", "choice", { choices: "klusstatus" }),
  f("datum", "date"),
  f("km", "number"),
  f("kost", "number"),
  f("notities", "long", { wide: true }),
];
const PART_FIELDS = [f("aantal", "number"), f("minimum", "number"), f("prijs", "number"), f("artikelnummer"), f("leverancier"), f("locatie"), f("url", "url"), f("notities", "long", { wide: true })];

const fail = (e: unknown) => toast(errorText(e), { kind: "error" });
const num = (v: unknown) => (v === null || v === undefined || v === "" ? null : Number(v));

function usePlan(path: "klussen" | "onderdelen"): { items: PlanItem[] | null; vehicles: Item[]; load: () => void } {
  const [items, setItems] = useState<PlanItem[] | null>(null);
  const [vehicles, setVehicles] = useState<Item[]>([]);
  const load = useCallback(() => {
    api.request<{ items: PlanItem[] }>("GET", `${PLAN}/${path}`).then((r) => setItems(r.items), fail);
  }, [path]);
  useEffect(load, [load]);
  useEffect(() => {
    api.request<{ items: Item[] }>("GET", V).then((r) => setVehicles(r.items), fail);
  }, []);
  return { items, vehicles, load };
}

/** Mag deze gebruiker een klus of onderdeel van dit voertuig wijzigen? */
function writable(item: PlanItem, vehicles: Item[]): boolean {
  const v = vehicles.find((x) => x.id === item.data.voertuig);
  return v?.shared ? v.shared.write : true;
}

function PlanDialog({ path, item, vehicles, onClose }: { path: "klussen" | "onderdelen"; item: PlanItem | null; vehicles: Item[]; onClose: (saved: boolean) => void }): JSX.Element {
  const defs = path === "klussen" ? TASK_FIELDS : PART_FIELDS;
  const start = path === "klussen" ? { soort: "onderhoud", prioriteit: "normaal", status: "gepland" } : { aantal: 1 };
  const mine = vehicles.filter((v) => !v.shared || v.shared.write);
  const [title, setTitle] = useState(item?.title ?? "");
  const [vehicle, setVehicle] = useState(String(item?.data.voertuig ?? (path === "klussen" ? (mine[0]?.id ?? "") : "")));
  const [values, setValues] = useState(() => formValues(defs, item?.data ?? start));
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const body = { title, data: { ...formData(defs, values), voertuig: vehicle || null } };
      if (item) await api.request("PATCH", `${PLAN}/${path}/${item.id}`, body);
      else await api.request("POST", `${PLAN}/${path}`, body);
      onClose(true);
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }
  const heading = path === "klussen" ? (item ? "thuis.plan.edit" : "thuis.plan.add") : item ? "thuis.parts.edit" : "thuis.parts.add";
  return (
    <Dialog title={t(heading)} onClose={() => onClose(false)}>
      <form className="thuis-dialogform" onSubmit={(e) => void submit(e)}>
        <div className="thuis-grid">
          <Field label={t("thuis.name")}>{(p) => <input {...p} required maxLength={300} value={title} onChange={(e) => setTitle(e.target.value)} data-autofocus />}</Field>
          <Field label={t("thuis.plan.vehicle")}>
            {(p) => (
              <select {...p} required={path === "klussen"} value={vehicle} onChange={(e) => setVehicle(e.target.value)}>
                {path === "onderdelen" && <option value="">{t("thuis.parts.loose")}</option>}
                {mine.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.title}
                  </option>
                ))}
              </select>
            )}
          </Field>
          {defs.map((d) => (
            <div key={d.key} className={d.wide ? "wide" : undefined}>
              <Field label={fieldLabel(path, d.key)}>{(p) => <FieldInput def={d} {...p} value={values[d.key] ?? ""} onChange={(v) => setValues((old) => ({ ...old, [d.key]: v }))} />}</Field>
            </div>
          ))}
        </div>
        {path === "klussen" && <p className="muted">{t("thuis.plan.help")}</p>}
        <div className="thuis-actions">
          <Button type="submit" variant="primary" busy={busy}>
            {t("thuis.save")}
          </Button>
          <Button onClick={() => onClose(false)}>{t("thuis.cancel")}</Button>
        </div>
      </form>
    </Dialog>
  );
}

/** In de planning en de voorraad betekenen sommige velden net iets anders. */
function fieldLabel(path: string, key: string): string {
  const own: Record<string, MessageKey> =
    path === "klussen" ? { km: "thuis.plan.atKm", datum: "thuis.plan.onDate", kost: "thuis.plan.expected" } : { prijs: "thuis.parts.each", locatie: "thuis.parts.place" };
  return own[key] ? t(own[key]) : label(key);
}

export function PlanningBoard(): JSX.Element {
  const { items, vehicles, load } = usePlan("klussen");
  const [editing, setEditing] = useState<PlanItem | "new" | null>(null);
  const [finishing, setFinishing] = useState<PlanItem | null>(null);
  const [only, setOnly] = useState("");
  const [over, setOver] = useState("");
  const shown = (items ?? []).filter((i) => !only || i.data.voertuig === only);
  const canAdd = vehicles.some((v) => !v.shared || v.shared.write);

  async function move(id: string, status: string) {
    await api.request("PATCH", `${PLAN}/klussen/${id}`, { data: { status } }).catch(fail);
    load();
  }
  async function remove(i: PlanItem) {
    if (!(await confirm({ title: t("thuis.remove"), message: t("thuis.plan.removeText", { name: i.title }), confirm: t("thuis.remove"), danger: true }))) return;
    await api.request("DELETE", `${PLAN}/klussen/${i.id}`).catch(fail);
    load();
  }
  const addButton = (
    <Button variant="primary" icon="star" onClick={() => setEditing("new")}>
      {t("thuis.plan.add")}
    </Button>
  );
  return (
    <>
      <PageTitle actions={canAdd ? addButton : undefined}>{t("thuis.plan.title")}</PageTitle>
      {items === null && <Spinner />}
      {items?.length === 0 && (
        <EmptyState icon="list" title={t("thuis.plan.title")}>
          {t(vehicles.length ? "thuis.plan.empty" : "thuis.plan.noVehicle")}
        </EmptyState>
      )}
      {items && items.length > 0 && (
        <>
          {vehicles.length > 1 && (
            <select className="thuis-only" aria-label={t("thuis.plan.vehicle")} value={only} onChange={(e) => setOnly(e.target.value)}>
              <option value="">{t("thuis.plan.allVehicles")}</option>
              {vehicles.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.title}
                </option>
              ))}
            </select>
          )}
          <div className="thuis-board">
            {STATES.map((s) => {
              const cards = shown.filter((i) => (i.data.status ?? "gepland") === s);
              return (
                <section
                  key={s}
                  className={over === s ? "over" : undefined}
                  aria-labelledby={`plan-${s}`}
                  onDragOver={(e) => {
                    e.preventDefault();
                    setOver(s);
                  }}
                  onDragLeave={() => setOver("")}
                  onDrop={(e) => {
                    e.preventDefault();
                    setOver("");
                    const id = e.dataTransfer.getData("text/plain");
                    if (shown.some((i) => i.id === id && i.data.status !== s)) void move(id, s);
                  }}
                >
                  <h2 id={`plan-${s}`}>
                    {choiceLabel("klusstatus", s)} <span className="muted">{cards.length}</span>
                  </h2>
                  {cards.map((i) => {
                    const write = writable(i, vehicles);
                    const due = [i.data.datum ? dateText(String(i.data.datum)) : "", i.data.km ? t("thuis.plan.kmValue", { km: fmt.number(Number(i.data.km)) }) : ""].filter(Boolean);
                    return (
                      <article key={i.id} className={`thuis-task ${String(i.data.prioriteit ?? "normaal")}`} draggable={write} onDragStart={(e) => e.dataTransfer.setData("text/plain", i.id)}>
                        <strong>{i.title}</strong>
                        <span className="muted">
                          <Link to={`/thuis/voertuigen/${String(i.data.voertuig)}`}>{i.vehicle}</Link> · {logLabel(String(i.data.soort ?? "onderhoud"))}
                          {i.data.prioriteit === "hoog" && ` · ${t("thuis.plan.urgent")}`}
                        </span>
                        {due.length > 0 && <span>{due.join(` ${t("thuis.plan.or")} `)}</span>}
                        {num(i.data.kost) !== null && <span>{t("thuis.plan.about", { amount: money(i.data.kost) })}</span>}
                        {!!i.data.notities && <span className="thuis-notes">{String(i.data.notities)}</span>}
                        {write && (
                          <span className="thuis-actions">
                            <select aria-label={t("thuis.plan.move", { name: i.title })} value={s} onChange={(e) => void move(i.id, e.target.value)}>
                              {STATES.map((x) => (
                                <option key={x} value={x}>
                                  {choiceLabel("klusstatus", x)}
                                </option>
                              ))}
                            </select>
                            <Button onClick={() => setFinishing(i)}>{t("thuis.plan.finish")}</Button>
                            <Button variant="ghost" onClick={() => setEditing(i)}>
                              {t("thuis.edit")}
                            </Button>
                            <Button variant="ghost" onClick={() => void remove(i)}>
                              {t("thuis.remove")}
                            </Button>
                          </span>
                        )}
                      </article>
                    );
                  })}
                </section>
              );
            })}
          </div>
        </>
      )}
      {editing && (
        <PlanDialog
          path="klussen"
          item={editing === "new" ? null : editing}
          vehicles={vehicles}
          onClose={(saved) => {
            setEditing(null);
            if (saved) load();
          }}
        />
      )}
      {finishing && (
        <FinishDialog
          task={finishing}
          km={num(vehicles.find((v) => v.id === finishing.data.voertuig)?.summary.km)}
          onClose={(done) => {
            setFinishing(null);
            if (done) load();
          }}
        />
      )}
    </>
  );
}

function FinishDialog({ task, km, onClose }: { task: PlanItem; km: number | null; onClose: (done: boolean) => void }): JSX.Element {
  const [at, setAt] = useState(today());
  const [stand, setStand] = useState(km === null ? "" : String(km));
  const [cost, setCost] = useState(task.data.kost ? String(task.data.kost) : "");
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await api.request("POST", `${PLAN}/klussen/${task.id}/klaar`, { at, km: num(stand), kost: num(cost) });
      toast(t("thuis.plan.finished"));
      onClose(true);
    } catch (err) {
      fail(err);
      setBusy(false);
    }
  }
  return (
    <Dialog title={t("thuis.plan.finishTitle", { name: task.title })} onClose={() => onClose(false)}>
      <form className="thuis-dialogform" onSubmit={(e) => void submit(e)}>
        <p className="muted">{t("thuis.plan.finishHelp", { vehicle: task.vehicle ?? "" })}</p>
        <div className="thuis-grid">
          <Field label={t("thuis.date")}>{(p) => <input {...p} type="date" required value={at} onChange={(e) => setAt(e.target.value)} />}</Field>
          <Field label={label("km")}>{(p) => <input {...p} type="number" min={0} step="any" value={stand} onChange={(e) => setStand(e.target.value)} />}</Field>
          <Field label={label("kost")}>{(p) => <input {...p} type="number" min={0} step="any" value={cost} onChange={(e) => setCost(e.target.value)} />}</Field>
        </div>
        <div className="thuis-actions">
          <Button type="submit" variant="primary" busy={busy}>
            {t("thuis.plan.finish")}
          </Button>
          <Button onClick={() => onClose(false)}>{t("thuis.cancel")}</Button>
        </div>
      </form>
    </Dialog>
  );
}

export function isLow(i: Pick<Item, "data">): boolean {
  const min = num(i.data.minimum);
  return min !== null && (num(i.data.aantal) ?? 0) <= min;
}

export function PartsPage(): JSX.Element {
  const { items, vehicles, load } = usePlan("onderdelen");
  const [editing, setEditing] = useState<PlanItem | "new" | null>(null);
  const [query, setQuery] = useState("");
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    const found = (items ?? []).filter((i) => !q || `${i.title} ${i.vehicle ?? ""} ${Object.values(i.data).join(" ")}`.toLowerCase().includes(q));
    return found.sort((a, b) => Number(isLow(b)) - Number(isLow(a)) || a.title.localeCompare(b.title));
  }, [items, query]);
  const value = shown.reduce((sum, i) => sum + (num(i.data.aantal) ?? 0) * (num(i.data.prijs) ?? 0), 0);
  async function remove(i: PlanItem) {
    if (!(await confirm({ title: t("thuis.remove"), message: t("thuis.parts.removeText", { name: i.title }), confirm: t("thuis.remove"), danger: true }))) return;
    await api.request("DELETE", `${PLAN}/onderdelen/${i.id}`).catch(fail);
    load();
  }
  return (
    <>
      <PageTitle
        actions={
          <Button variant="primary" icon="star" onClick={() => setEditing("new")}>
            {t("thuis.parts.add")}
          </Button>
        }
      >
        {t("thuis.parts.title")}
      </PageTitle>
      {items === null && <Spinner />}
      {items?.length === 0 && (
        <EmptyState icon="list" title={t("thuis.parts.title")}>
          {t("thuis.parts.empty")}
        </EmptyState>
      )}
      {items && items.length > 0 && (
        <>
          <input type="search" className="thuis-only" placeholder={t("thuis.search")} aria-label={t("thuis.search")} value={query} onChange={(e) => setQuery(e.target.value)} />
          {value > 0 && <p className="thuis-banner">{t("thuis.parts.value", { amount: money(value) })}</p>}
          <div className="thuis-table-wrap">
            <table className="thuis-table">
              <thead>
                <tr>
                  <th>{t("thuis.name")}</th>
                  <th>{label("aantal")}</th>
                  <th>{t("thuis.parts.each")}</th>
                  <th>{t("thuis.plan.vehicle")}</th>
                  <th>{t("thuis.details")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {shown.map((i) => (
                  <tr key={i.id}>
                    <td>
                      {i.data.url ? (
                        <a href={String(i.data.url)} target="_blank" rel="noreferrer noopener">
                          {i.title}
                        </a>
                      ) : (
                        i.title
                      )}
                    </td>
                    <td>
                      {fmt.number(num(i.data.aantal) ?? 0)}
                      {isLow(i) && <span className="thuis-late"> · {t("thuis.parts.low")}</span>}
                    </td>
                    <td>{num(i.data.prijs) === null ? "" : money(i.data.prijs)}</td>
                    <td>{i.vehicle ?? <span className="muted">{t("thuis.parts.loose")}</span>}</td>
                    <td>{[i.data.artikelnummer, i.data.leverancier, i.data.locatie, i.data.notities].filter(Boolean).join(" · ")}</td>
                    <td>
                      {writable(i, vehicles) && (
                        <span className="thuis-actions">
                          <Button variant="ghost" onClick={() => setEditing(i)}>
                            {t("thuis.edit")}
                          </Button>
                          <Button variant="ghost" onClick={() => void remove(i)}>
                            {t("thuis.remove")}
                          </Button>
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {editing && (
        <PlanDialog
          path="onderdelen"
          item={editing === "new" ? null : editing}
          vehicles={vehicles}
          onClose={(saved) => {
            setEditing(null);
            if (saved) load();
          }}
        />
      )}
    </>
  );
}

/** Een onderdeel uit de voorraad op een beurt boeken. */
export function UsePartDialog({ item, log, onClose }: { item: Item; log: LogEntry; onClose: (used: boolean) => void }): JSX.Element {
  const [parts, setParts] = useState<PlanItem[] | null>(null);
  const [id, setId] = useState("");
  const [count, setCount] = useState("1");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.request<{ items: PlanItem[] }>("GET", `${PLAN}/onderdelen`).then((r) => {
      const usable = r.items.filter((p) => (num(p.data.aantal) ?? 0) > 0 && (!p.data.voertuig || p.data.voertuig === item.id));
      setParts(usable);
      setId(usable[0]?.id ?? "");
    }, fail);
  }, [item.id]);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await api.request("POST", `${PLAN}/onderdelen/${id}/gebruik`, { aantal: Number(count), log_id: log.id });
      onClose(true);
    } catch (err) {
      fail(err);
      setBusy(false);
    }
  }
  return (
    <Dialog title={t("thuis.parts.use")} onClose={() => onClose(false)}>
      {parts === null ? (
        <Spinner />
      ) : parts.length === 0 ? (
        <p className="muted">{t("thuis.parts.nothing")}</p>
      ) : (
        <form className="thuis-dialogform" onSubmit={(e) => void submit(e)}>
          <p className="muted">{t("thuis.parts.useHelp")}</p>
          <div className="thuis-grid">
            <Field label={t("thuis.parts.part")}>
              {(p) => (
                <select {...p} value={id} onChange={(e) => setId(e.target.value)}>
                  {parts.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.title} ({fmt.number(num(x.data.aantal) ?? 0)})
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label={label("aantal")}>{(p) => <input {...p} type="number" min={0.001} step="any" required value={count} onChange={(e) => setCount(e.target.value)} />}</Field>
          </div>
          <div className="thuis-actions">
            <Button type="submit" variant="primary" busy={busy}>
              {t("thuis.parts.use")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

/** Het onderhoudsboekje van een voertuig, om af te drukken (of als pdf te bewaren) en als CSV. */
export function Report({ item, onClose }: { item: Item; onClose: () => void }): JSX.Element {
  const [costs, setCosts] = useState(true);
  const [fuel, setFuel] = useState(false);
  const kinds = fuel ? null : [...PART_LOGS, "kost"];
  const logs = (item.logs ?? []).filter((x) => !kinds || kinds.includes(x.kind));
  const s = item.summary;
  async function csv() {
    try {
      const res = await api.rawRequest(`${V}/${item.id}/log.csv`);
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = `${item.title}.csv`;
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
    } catch (e) {
      fail(e);
    }
  }
  return (
    <article className="thuis-detail thuis-report">
      <div className="thuis-actions thuis-noprint">
        <Button variant="primary" onClick={() => window.print()}>
          {t("thuis.report.print")}
        </Button>
        <Button onClick={() => void csv()}>{t("thuis.report.csv")}</Button>
        <Button variant="ghost" onClick={onClose}>
          {t("thuis.report.back")}
        </Button>
        <label className="check">
          <input type="checkbox" checked={costs} onChange={(e) => setCosts(e.target.checked)} />
          {t("thuis.report.costs")}
        </label>
        <label className="check">
          <input type="checkbox" checked={fuel} onChange={(e) => setFuel(e.target.checked)} />
          {t("thuis.report.all")}
        </label>
      </div>
      <h2>{t("thuis.report.title", { name: item.title })}</h2>
      <p className="muted">{t("thuis.report.made", { date: dateText(today()) })}</p>
      <dl className="thuis-fields">
        {SECTIONS.voertuigen.fields
          .filter((d) => ["merk", "model", "bouwjaar", "nummerplaat", "vin", "brandstof", "kleur", "aankoopdatum", "keuring_tot"].includes(d.key) && show(d, item.data[d.key]))
          .map((d) => (
            <div key={d.key}>
              <dt>{label(d.key)}</dt>
              <dd>{show(d, item.data[d.key])}</dd>
            </div>
          ))}
        {num(s.km) !== null && (
          <div>
            <dt>{t("thuis.vehicle.km")}</dt>
            <dd>{`${fmt.number(Number(s.km))} km`}</dd>
          </div>
        )}
        {num(s.usage_avg) !== null && (
          <div>
            <dt>{t("thuis.vehicle.usage")}</dt>
            <dd>{`${fmt.number(Number(s.usage_avg))} l/100 km`}</dd>
          </div>
        )}
        {num(s.kwh_avg) !== null && (
          <div>
            <dt>{t("thuis.vehicle.usage")}</dt>
            <dd>{`${fmt.number(Number(s.kwh_avg))} kWh/100 km`}</dd>
          </div>
        )}
        {costs && (
          <div>
            <dt>{t("thuis.report.upkeep")}</dt>
            <dd>{money(s.other_cost)}</dd>
          </div>
        )}
      </dl>
      {logs.length === 0 ? (
        <p className="muted">{t("thuis.noLog")}</p>
      ) : (
        <table className="thuis-table">
          <thead>
            <tr>
              <th>{t("thuis.date")}</th>
              <th>{label("km")}</th>
              <th>{t("thuis.kind")}</th>
              <th>{t("thuis.details")}</th>
              {costs && <th>{label("kost")}</th>}
            </tr>
          </thead>
          <tbody>
            {logs.map((x) => (
              <tr key={x.id}>
                <td>{dateText(x.at)}</td>
                <td>{num(x.data.km) === null ? "" : fmt.number(Number(x.data.km))}</td>
                <td>{logLabel(x.kind)}</td>
                <td>{logText(x, ["km", "kost", "prijs"])}</td>
                {costs && <td>{num(x.data.kost ?? x.data.prijs) === null ? "" : money(x.data.kost ?? x.data.prijs)}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </article>
  );
}
