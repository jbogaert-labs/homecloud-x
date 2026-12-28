import { describe, expect, it } from "vitest";
import { checkReport, stateText } from "./report";
import type { Checked } from "./shared";

const signature: Checked = {
  field: "Signature1",
  kind: "signature",
  state: "ok",
  signer: "Jan <b>Janssens</b>",
  issuer: "Citizen CA",
  signed_at: "2026-12-28T13:05:00Z",
  timestamp: null,
  changed_after: "other",
  qualified: true,
  algorithm: "sha256",
};
const stamp: Checked = { field: "Timestamp1", kind: "timestamp", state: "ok", signer: "TSA", issuer: "TSA CA", timestamp: "2026-12-28T13:06:00Z", changed_after: "none" };

describe("the report of a signature check", () => {
  it("names every signature and timestamp, with the same words as the screen", () => {
    const html = checkReport("contract & bijlage.pdf", [signature, stamp, { field: "Kapot", state: "broken" }], new Date("2026-12-28T14:00:00Z"), "nl");
    expect(html.startsWith('<!doctype html><html lang="nl">')).toBe(true);
    expect(html).toContain("contract &amp; bijlage.pdf");
    expect(html).toContain(`1. ${stateText(signature)}`);
    expect(html).toContain(`2. ${stateText(stamp)}`);
    expect(html).toContain(`<h2 class="bad">3. ${stateText({ field: "Kapot", state: "broken" })}</h2>`);
    expect(html).toContain("SHA256");
    expect(html).toContain("Timestamp1");
    // A change after signing that is not allowed stands out
    expect(html).toContain('<p class="bad">');
  });

  it("does not let a name in a certificate become markup", () => {
    const html = checkReport("a.pdf", [signature], new Date("2026-12-28T14:00:00Z"), "nl");
    expect(html).toContain("Jan &lt;b&gt;Janssens&lt;/b&gt;");
    expect(html).not.toContain("<b>Janssens");
  });

  it("says so when there is nothing", () => {
    const html = checkReport("a.pdf", [], new Date("2026-12-28T14:00:00Z"), "en");
    expect(html).not.toContain("<h2");
    expect(html).toContain('lang="en"');
  });
});
