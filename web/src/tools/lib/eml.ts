// An e-mail saved as a file (.eml), read in the browser: the headers that matter, the body (HTML
// or plain text), the pictures the mail carries along (cid:) and the names of the attachments.
// A small MIME reader of our own (RFC 5322, 2045 to 2047 and 2231). Nothing is fetched from the
// internet and nothing is run.

export interface MailPicture {
  name: string;
  data: Uint8Array;
}

export interface Mail {
  subject: string;
  from: string;
  to: string;
  cc: string;
  date: string;
  html: string | null;
  text: string | null;
  /** The pictures of the mail by their Content-ID, without the angle brackets */
  inline: Map<string, MailPicture>;
  /** The names of the attachments, in the order of the mail */
  attachments: string[];
}

const MAX_DEPTH = 10;
const MAX_PARTS = 500;

/** One character per byte, so the mail can be cut up before its character sets are known. */
function binary(d: Uint8Array): string {
  let s = "";
  for (let i = 0; i < d.length; i += 0x8000) s += String.fromCharCode(...d.subarray(i, i + 0x8000));
  return s;
}

function bytes(s: string): Uint8Array {
  const out = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
  return out;
}

/** Text in the character set the mail names; without a (known) name UTF-8, else Windows-1252. */
function decodeText(d: Uint8Array, charset: string): string {
  if (charset) {
    try {
      return new TextDecoder(charset.trim()).decode(d);
    } catch {
      // a name the browser does not know: guess below
    }
  }
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(d);
  } catch {
    return new TextDecoder("windows-1252").decode(d);
  }
}

function base64(s: string): Uint8Array | null {
  try {
    return bytes(atob(s.replace(/[^A-Za-z0-9+/]/g, "")));
  } catch {
    return null;
  }
}

function quoted(s: string): Uint8Array {
  return bytes(s.replace(/=[ \t]*\r?\n/g, "").replace(/=([0-9A-Fa-f]{2})/g, (_, hex: string) => String.fromCharCode(parseInt(hex, 16))));
}

/** A header value as text: bytes outside ASCII as UTF-8, and the encoded words (=?utf-8?B?…?=). */
function words(value: string): string {
  const text = /[\x80-\xff]/.test(value) ? decodeText(bytes(value), "") : value;
  return text
    .replace(/(=\?[^?\s]+\?[bBqQ]\?[^?\s]*\?=)\s+(?==\?[^?\s]+\?[bBqQ]\?)/g, "$1")
    .replace(/=\?([^?\s]+)\?([bBqQ])\?([^?\s]*)\?=/g, (all: string, charset: string, kind: string, data: string) => {
      const raw = kind.toLowerCase() === "b" ? base64(data) : quoted(data.replace(/_/g, " "));
      return raw ? decodeText(raw, charset.split("*")[0]) : all;
    })
    .trim();
}

/** A parameter of a header value: name=value, name="value", or in pieces and percent-encoded
 *  (name*0*=utf-8''…; name*1*=…) as mail programs write a long file name. */
function param(value: string, name: string): string {
  const found: { n: number; coded: boolean; text: string }[] = [];
  const re = new RegExp(`;\\s*${name}(?:\\*(\\d+))?(\\*)?\\s*=\\s*("(?:[^"\\\\]|\\\\.)*"|[^;]*)`, "gi");
  for (const m of value.matchAll(re)) {
    const raw = m[3].trim();
    found.push({ n: Number(m[1] ?? 0), coded: m[2] === "*", text: raw.startsWith('"') ? raw.slice(1, -1).replace(/\\(.)/g, "$1") : raw });
  }
  if (!found.length) return "";
  if (!found.some((f) => f.coded)) return words(found.sort((a, b) => a.n - b.n).map((f) => f.text).join(""));
  found.sort((a, b) => a.n - b.n);
  let charset = "";
  const text = found
    .map((f, i) => {
      if (!f.coded) return f.text;
      let piece = f.text;
      const lead = i === 0 ? /^([^']*)'[^']*'(.*)$/.exec(piece) : null;
      if (lead) [charset, piece] = [lead[1], lead[2]];
      return piece.replace(/%([0-9A-Fa-f]{2})/g, (_, hex: string) => String.fromCharCode(parseInt(hex, 16)));
    })
    .join("");
  return decodeText(bytes(text), charset).trim();
}

interface Part {
  headers: Map<string, string>;
  body: string;
}

/** The headers (names in lower case, the first of each) and the body of a mail or a part. */
function split(raw: string): Part {
  const headers = new Map<string, string>();
  const blank = /^\r?\n/.exec(raw);
  if (blank) return { headers, body: raw.slice(blank[0].length) };
  const gap = /\r?\n\r?\n/.exec(raw);
  const head = gap ? raw.slice(0, gap.index) : raw;
  for (const line of head.replace(/\r?\n[ \t]+/g, " ").split(/\r?\n/)) {
    const at = line.indexOf(":");
    const key = line.slice(0, Math.max(at, 0)).trim().toLowerCase();
    if (key && !headers.has(key)) headers.set(key, line.slice(at + 1).trim());
  }
  return { headers, body: gap ? raw.slice(gap.index + gap[0].length) : "" };
}

const escapeRe = (s: string): string => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

function walk(raw: string, mail: Mail, depth: number, seen: { parts: number }): void {
  if (++seen.parts > MAX_PARTS) return;
  const part = split(raw);
  const contentType = part.headers.get("content-type") ?? "text/plain";
  const type = contentType.split(";")[0].trim().toLowerCase();
  if (type.startsWith("multipart/")) {
    const boundary = escapeRe(param(contentType, "boundary"));
    if (!boundary || depth >= MAX_DEPTH) return;
    const end = new RegExp(`(?:^|\\r?\\n)--${boundary}--`).exec(part.body);
    const inner = end ? part.body.slice(0, end.index) : part.body;
    // What stands before the first boundary is a note for old mail programs, not a part
    for (const piece of inner.split(new RegExp(`(?:^|\\r?\\n)--${boundary}[ \\t]*\\r?\\n`)).slice(1)) walk(piece, mail, depth + 1, seen);
    return;
  }
  const encoding = (part.headers.get("content-transfer-encoding") ?? "").trim().toLowerCase();
  const data = (encoding === "base64" ? base64(part.body) : encoding === "quoted-printable" ? quoted(part.body) : null) ?? bytes(part.body);
  const disposition = part.headers.get("content-disposition") ?? "";
  const name = param(disposition, "filename") || param(contentType, "name");
  const attached = /^\s*attachment/i.test(disposition);
  const id = (part.headers.get("content-id") ?? "").trim().replace(/^<|>$/g, "");
  if (!attached && type === "text/html" && mail.html === null) mail.html = decodeText(data, param(contentType, "charset"));
  else if (!attached && !name && type === "text/plain" && mail.text === null) mail.text = decodeText(data, param(contentType, "charset"));
  else if (!attached && id && type.startsWith("image/") && !mail.inline.has(id)) mail.inline.set(id, { name, data });
  else if (type === "message/rfc822") mail.attachments.push(name || `${words(split(binary(data)).headers.get("subject") ?? "") || "message"}.eml`);
  else mail.attachments.push(name || type);
}

/** Reads a mail. What is no mail has none of the headers; the caller decides what to do then. */
export function readEml(file: Uint8Array): Mail {
  const raw = binary(file);
  const top = split(raw).headers;
  const header = (name: string): string => words(top.get(name) ?? "");
  const mail: Mail = {
    subject: header("subject"),
    from: header("from"),
    to: header("to"),
    cc: header("cc"),
    date: header("date"),
    html: null,
    text: null,
    inline: new Map(),
    attachments: [],
  };
  walk(raw, mail, 0, { parts: 0 });
  return mail;
}
