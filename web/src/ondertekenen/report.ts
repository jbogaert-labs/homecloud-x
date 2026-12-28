// What Check found, as a page to print or to save as PDF (the print window of the browser): the
// file, when it was checked, and per signature or timestamp the same facts as on the screen.
import { fmt, type MessageKey, t } from "../i18n";
import type { Checked } from "./shared";

export const CHANGED = {
  none: "ondertekenen.check.changedNone",
  form: "ondertekenen.check.changedForm",
  annotations: "ondertekenen.check.changedAnnotations",
  other: "ondertekenen.check.changedOther",
} as const;

export const REPORT_CSS =
  "body{font:11pt/1.5 system-ui,sans-serif;margin:2rem;color:#111}h1{font-size:16pt;margin:0 0 .3rem}h2{font-size:12pt;margin:1.4rem 0 .3rem}" +
  "table{border-collapse:collapse}th{text-align:left;font-weight:600;padding:.1rem 1.2rem .1rem 0;vertical-align:top}td{padding:.1rem 0}" +
  ".bad{color:#b00020}.muted{color:#555}@page{margin:2cm}";

const ENTITIES: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" };
const esc = (v: string): string => v.replace(/[&<>"]/g, (ch) => ENTITIES[ch]);

/** The state of one signature or timestamp, in the words of the screen. */
export function stateText(s: Checked): string {
  if (s.state === "broken") return t("ondertekenen.check.broken");
  if (s.kind === "timestamp") return t(s.state === "ok" ? "ondertekenen.check.okStamp" : "ondertekenen.check.invalidStamp");
  return t(s.state === "ok" ? "ondertekenen.check.ok" : "ondertekenen.check.invalid");
}

export function checkReport(name: string, found: readonly Checked[], when: Date, lang: string): string {
  const time = (v: string | null | undefined, none: string) => (v ? fmt.dateTime(v) : none);
  const parts = found.map((s, i) => {
    const rows: [MessageKey, string][] = [];
    if (s.state !== "broken") {
      const stamp = s.kind === "timestamp";
      rows.push([stamp ? "ondertekenen.check.stampBy" : "ondertekenen.check.signer", s.signer ?? "–"], ["ondertekenen.check.issuer", s.issuer ?? "–"]);
      if (stamp) rows.push(["ondertekenen.check.stampAt", time(s.timestamp, "–")]);
      else {
        rows.push(["ondertekenen.check.signedAt", time(s.signed_at, "–")], ["ondertekenen.check.timestamp", time(s.timestamp, t("ondertekenen.check.noTimestamp"))]);
        if (s.algorithm) rows.push(["ondertekenen.check.algorithm", s.algorithm.toUpperCase()]);
      }
    }
    rows.push(["ondertekenen.check.field", s.field]);
    const facts: string[] = [];
    if (s.state !== "broken") {
      if (s.changed_after) facts.push(`<p${s.changed_after === "other" ? ' class="bad"' : ""}>${esc(t(CHANGED[s.changed_after]))}</p>`);
      if (s.kind !== "timestamp") facts.push(`<p>${esc(s.qualified ? t("ondertekenen.check.qualified") : t("ondertekenen.check.notQualified"))}</p>`);
    }
    return (
      `<h2${s.state === "ok" ? "" : ' class="bad"'}>${i + 1}. ${esc(stateText(s))}</h2>` +
      `<table>${rows.map(([k, v]) => `<tr><th>${esc(t(k))}</th><td>${esc(v)}</td></tr>`).join("")}</table>` +
      facts.join("")
    );
  });
  const title = t("ondertekenen.check.reportTitle");
  return (
    `<!doctype html><html lang="${esc(lang)}"><head><meta charset="utf-8"><title>${esc(`${title} - ${name}`)}</title></head><body>` +
    `<h1>${esc(title)}</h1><p><strong>${esc(name)}</strong><br><span class="muted">${esc(t("ondertekenen.check.reportWhen", { when: fmt.dateTime(when.toISOString()) }))}</span></p>` +
    (parts.length ? parts.join("") : `<p>${esc(t("ondertekenen.check.none"))}</p>`) +
    `<p class="muted">${esc(t("ondertekenen.check.trustNote"))}</p></body></html>`
  );
}
