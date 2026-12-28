import { describe, expect, it } from "vitest";
import { docToHtml, emlToDoc, formatOf, plain, readDoc } from "./ebook";
import { readEml } from "./eml";

const enc = new TextEncoder();
const PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==";

// A mail as a mail program saves it: text and HTML side by side, a picture in the text, and a PDF
const MAIL = [
  "Return-Path: <eva@example.com>",
  "From: =?UTF-8?Q?Eva_De_Sm=C3=A9t?= <eva@example.com>",
  "To: Jonas <jonas@example.com>,",
  " Team <team@example.com>",
  "Subject: =?utf-8?B?T2ZmZXJ0ZSDigqwgMTIwMA==?=",
  " =?utf-8?Q?_voor_caf=C3=A9?=",
  "Date: Mon, 28 Dec 2026 14:05:43 +0100",
  "MIME-Version: 1.0",
  'Content-Type: multipart/mixed; boundary="outer"',
  "",
  "This is a multi-part message in MIME format.",
  "--outer",
  'Content-Type: multipart/related; boundary="rel"',
  "",
  "--rel",
  "Content-Type: multipart/alternative;",
  ' boundary="alt"',
  "",
  "--alt",
  'Content-Type: text/plain; charset="utf-8"',
  "Content-Transfer-Encoding: quoted-printable",
  "",
  "Dag Jonas,=20",
  "de offerte voor het caf=C3=A9 zit in bijlage, met een hele lange regel die =",
  "doorloopt.",
  "--alt",
  "Content-Type: text/html; charset=utf-8",
  "Content-Transfer-Encoding: quoted-printable",
  "",
  "<html><body><h1>Offerte</h1><p>Dag <b>Jonas</b>, de offerte voor het caf=C3=A9.</p>",
  '<p><img src=3D"cid:logo@example.com" alt=3D"logo"><img src=3D"https://example.com/pixel.gif" alt=3D"teller"></p>',
  "<script>alert(1)</script></body></html>",
  "--alt--",
  "--rel",
  "Content-Type: image/png; name=logo.png",
  "Content-Transfer-Encoding: base64",
  "Content-ID: <logo@example.com>",
  "Content-Disposition: inline; filename=logo.png",
  "",
  PNG.slice(0, 40),
  PNG.slice(40),
  "--rel--",
  "--outer",
  "Content-Type: application/pdf",
  "Content-Transfer-Encoding: base64",
  "Content-Disposition: attachment;",
  " filename*0*=utf-8''offerte%20caf%C3%A9;",
  " filename*1*=%202026.pdf",
  "",
  "JVBERi0xLjQK",
  "--outer--",
  "",
].join("\r\n");

describe("e-mail (.eml)", () => {
  it("reads the headers, both bodies, the picture and the attachment", () => {
    const mail = readEml(enc.encode(MAIL));
    expect(mail.subject).toBe("Offerte € 1200 voor café");
    expect(mail.from).toBe("Eva De Smét <eva@example.com>");
    expect(mail.to).toBe("Jonas <jonas@example.com>, Team <team@example.com>");
    expect(mail.date).toBe("Mon, 28 Dec 2026 14:05:43 +0100");
    expect(mail.text).toBe("Dag Jonas, \r\nde offerte voor het café zit in bijlage, met een hele lange regel die doorloopt.");
    expect(mail.html).toContain("<p>Dag <b>Jonas</b>, de offerte voor het café.</p>");
    expect(mail.html).toContain('src="cid:logo@example.com"');
    expect([...mail.inline.keys()]).toEqual(["logo@example.com"]);
    expect(mail.inline.get("logo@example.com")?.data.length).toBe(atob(PNG).length);
    expect(mail.attachments).toEqual(["offerte café 2026.pdf"]);
  });

  it("becomes a document: subject, who and when, the text, the names of the attachments", async () => {
    const doc = await readDoc("eml", enc.encode(MAIL), "bericht.eml");
    expect(doc.title).toBe("Offerte € 1200 voor café");
    expect(doc.author).toBe("Eva De Smét <eva@example.com>");
    expect(doc.blocks.map((b) => [b.kind, plain(b)])).toEqual([
      ["h1", "Offerte € 1200 voor café"],
      ["p", "Van: Eva De Smét <eva@example.com>\nAan: Jonas <jonas@example.com>, Team <team@example.com>\nDatum: Mon, 28 Dec 2026 14:05:43 +0100"],
      ["hr", ""],
      // The heading of the mail is no chapter of its own
      ["h2", "Offerte"],
      ["p", "Dag Jonas, de offerte voor het café."],
      // The picture the mail carries is shown; the one on the internet is only its description
      ["img", "logo"],
      ["p", "[teller]"],
      ["hr", ""],
      ["p", "Bijlagen: offerte café 2026.pdf"],
    ]);
    expect(doc.images?.size).toBe(1);
    const html = docToHtml(doc);
    expect(html).toContain("data:image/png;base64,");
    // Nothing of the mail runs or calls home in the page that gets printed
    expect(html).not.toContain("<script");
    expect(html).not.toContain("example.com/pixel.gif");
  });

  it("reads a plain mail in an old character set, with bare line feeds", () => {
    const head = "From: Piet <piet@example.com>\nSubject: Caf\xe9 om 8 uur\nContent-Type: text/plain; charset=iso-8859-1\nContent-Transfer-Encoding: 8bit\n\n";
    const body = "Tot straks in het caf\xe9.\n\nGroeten,\nPiet\n";
    const file = Uint8Array.from(head + body, (c) => c.charCodeAt(0));
    const mail = readEml(file);
    // A header in bytes that are no UTF-8 is read as Windows-1252
    expect(mail.subject).toBe("Café om 8 uur");
    expect(mail.text).toBe("Tot straks in het café.\n\nGroeten,\nPiet\n");
    expect(mail.html).toBeNull();
    const doc = emlToDoc(file, "x");
    expect(doc.blocks.slice(3).map(plain)).toEqual(["Tot straks in het café.", "Groeten,\nPiet"]);
  });

  it("lists a picture the text does not show, and a forwarded mail, as attachments", () => {
    const mail = [
      "From: a@example.com",
      "Subject: Foto",
      "Content-Type: multipart/mixed; boundary=b1",
      "",
      "--b1",
      "Content-Type: text/plain",
      "",
      "Zie de foto.",
      "--b1",
      "Content-Type: image/png",
      "Content-ID: <foto1>",
      "Content-Transfer-Encoding: base64",
      'Content-Disposition: inline; filename="=?utf-8?Q?vakantie_=C3=A9=C3=A9n.png?="',
      "",
      PNG,
      "--b1",
      "Content-Type: message/rfc822",
      "",
      "From: b@example.com",
      "Subject: Doorgestuurd",
      "",
      "Hallo",
      // No closing boundary: a mail that was cut off still gives what is there
    ].join("\n");
    const doc = emlToDoc(enc.encode(mail));
    expect(plain(doc.blocks[doc.blocks.length - 1])).toBe("Bijlagen: Doorgestuurd.eml, vakantie één.png");
    expect(doc.images).toBeUndefined();
  });

  it("refuses a file that is no mail, and knows the format by its name", () => {
    expect(() => emlToDoc(enc.encode("zomaar wat tekst\n\nzonder kopregels"))).toThrow();
    expect(formatOf("Bericht.EML")).toBe("eml");
  });
});
