// E-books en documenten omzetten (ConvertX/calibre/pandoc-achtig, eigen code): EPUB, FB2, Word
// (docx), Kindle (MOBI, AZW3: alleen lezen), Markdown, HTML en tekst naar elkaar. Alles gaat via
// één eenvoudig model: blokken (koppen, alinea's, lijstpunten, citaten, code, lijnen, afbeeldingen)
// met stukjes tekst (vet, schuin, code, link). Lezen kan zonder DOM (eigen tokenizer), zodat het ook in de tests werkt.

import { readEml } from "./eml";
import { escapeHtml, markdownToHtml } from "./markdown";
import { type MobiBook, readMobi, writeMobi } from "./mobi";
import { say } from "./say";
import { readZip, writeZip, type ZipEntry } from "./zip";

export interface Run {
  text: string;
  b?: boolean;
  i?: boolean;
  code?: boolean;
  href?: string;
}

export type BlockKind = "h1" | "h2" | "h3" | "p" | "li" | "oli" | "quote" | "pre" | "hr" | "img";

export interface Block {
  kind: BlockKind;
  /** Bij een afbeelding: de omschrijving */
  runs: Run[];
  /** De sleutel van de afbeelding in Doc.images */
  src?: string;
}

export interface Picture {
  mime: string;
  data: Uint8Array;
}

export interface Doc {
  title: string;
  author: string;
  blocks: Block[];
  images?: Map<string, Picture>;
  /** De sleutel van de omslag */
  cover?: string;
}

export type OutFormat = "md" | "html" | "txt" | "epub" | "docx" | "fb2" | "mobi";
/** An e-mail (.eml) can only be read: the way to a PDF or a document of a saved mail. */
export type InFormat = OutFormat | "eml";

export const IN_FORMATS: readonly InFormat[] = ["epub", "mobi", "docx", "fb2", "md", "html", "txt", "eml"];

const dec = new TextDecoder();
const enc = new TextEncoder();

/** Het formaat volgens de naam, of null. */
export function formatOf(name: string): InFormat | null {
  const ext = /\.([^.]+)$/.exec(name.toLowerCase())?.[1] ?? "";
  if (ext === "markdown") return "md";
  if (ext === "htm" || ext === "xhtml") return "html";
  if (ext === "text") return "txt";
  if (ext === "azw" || ext === "azw3" || ext === "prc") return "mobi";
  return (IN_FORMATS as readonly string[]).includes(ext) ? (ext as InFormat) : null;
}

export const plain = (b: Block): string => b.runs.map((r) => r.text).join("");

// --- afbeeldingen ---

/** De soort volgens de eerste bytes; null = geen afbeelding die we kennen. */
export function imageMime(d: Uint8Array): string | null {
  const head = String.fromCharCode(...d.subarray(0, 12));
  if (head.startsWith("\xff\xd8\xff")) return "image/jpeg";
  if (head.startsWith("\x89PNG")) return "image/png";
  if (head.startsWith("GIF8")) return "image/gif";
  if (head.startsWith("RIFF") && head.endsWith("WEBP")) return "image/webp";
  if (/<svg[\s>]/.test(dec.decode(d.subarray(0, 1000)))) return "image/svg+xml";
  return null;
}

/** Breedte en hoogte van JPEG, PNG en GIF (voor Word), of null. */
export function imageSize(p: Picture): [number, number] | null {
  const d = p.data;
  const v = new DataView(d.buffer, d.byteOffset, d.byteLength);
  if (p.mime === "image/png" && d.length > 24) return [v.getUint32(16), v.getUint32(20)];
  if (p.mime === "image/gif" && d.length > 10) return [v.getUint16(6, true), v.getUint16(8, true)];
  if (p.mime !== "image/jpeg") return null;
  for (let at = 2; at + 9 < d.length; ) {
    const m = d[at + 1];
    if (d[at] !== 0xff) return null;
    if (m === 0xff) at++;
    else if (m >= 0xc0 && m <= 0xcf && m !== 0xc4 && m !== 0xc8 && m !== 0xcc) return [v.getUint16(at + 7), v.getUint16(at + 5)];
    else at += 2 + v.getUint16(at + 2);
  }
  return null;
}

function toBase64(d: Uint8Array): string {
  let s = "";
  for (let i = 0; i < d.length; i += 0x8000) s += String.fromCharCode(...d.subarray(i, i + 0x8000));
  return btoa(s);
}

function fromBase64(s: string): Uint8Array | null {
  try {
    return Uint8Array.from(atob(s.replace(/\s+/g, "")), (c) => c.charCodeAt(0));
  } catch {
    return null;
  }
}

/** Verzamelt de afbeeldingen van een boek: elk bestand één keer. */
class Pictures {
  readonly map = new Map<string, Picture>();
  add(key: string, data: Uint8Array | null | undefined): string | null {
    if (this.map.has(key)) return key;
    const mime = data ? imageMime(data) : null;
    if (!data || !mime) return null;
    this.map.set(key, { mime, data });
    return key;
  }
}

/** Van het adres in de HTML naar de sleutel van de afbeelding (null: alleen de omschrijving). */
type FindImage = (src: string) => string | null;

const attrOf = (attrs: string, name: string): string | null => {
  const m = new RegExp(`(?:^|\\s)${name}\\s*=\\s*("([^"]*)"|'([^']*)')`, "i").exec(attrs);
  return m ? decodeEntities(m[2] ?? m[3]) : null;
};

// --- HTML lezen (ook XHTML uit epub en het omgezette FB2) ---

const ENTITIES: Record<string, string> = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " ", hellip: "…", mdash: "—", ndash: "–", lsquo: "‘", rsquo: "’", ldquo: "“", rdquo: "”", euro: "€", copy: "©" };

export function decodeEntities(s: string): string {
  return s.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (m, e: string) => {
    if (e[0] === "#") {
      const code = e[1] === "x" || e[1] === "X" ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10);
      return code > 0 && code < 0x110000 ? String.fromCodePoint(code) : m;
    }
    return ENTITIES[e.toLowerCase()] ?? m;
  });
}

const BLOCK_TAGS: Record<string, BlockKind> = { h1: "h1", h2: "h2", h3: "h3", h4: "h3", h5: "h3", h6: "h3", p: "p", div: "p", pre: "pre", tr: "p", dt: "p", dd: "p", figcaption: "p", caption: "p" };

const SKIP = new Set(["script", "style", "head", "svg", "math"]);

/** De HTML zonder wat geen tekst is: commentaar, instructies, scripts, stijlen en de kop. Van een
 * SVG blijft de afbeelding over (zo staat de omslag vaak in een EPUB), van CDATA de tekst. In één
 * keer van voor naar achter; wat niet afgesloten is, loopt tot het eind. */
function textParts(html: string): string {
  const low = html.toLowerCase();
  const out: string[] = [];
  let at = 0;
  /** Vanaf hier tot voorbij `end`; geeft wat ertussen stond. */
  const until = (from: number, end: string): string => {
    const stop = low.indexOf(end, from);
    at = stop < 0 ? html.length : stop + end.length;
    return html.slice(from, stop < 0 ? html.length : stop);
  };
  while (at < html.length) {
    const open = html.indexOf("<", at);
    if (open < 0) break;
    out.push(html.slice(at, open));
    if (low.startsWith("<!--", open)) until(open + 4, "-->");
    else if (low.startsWith("<![cdata[", open)) out.push(escapeHtml(until(open + 9, "]]>")));
    else if (low.startsWith("<?", open)) until(open + 2, "?>");
    else if (low.startsWith("<!", open)) until(open + 2, ">");
    else {
      const tag = /^[a-z][\w-]*/.exec(low.slice(open + 1, open + 12))?.[0] ?? "";
      if (!SKIP.has(tag)) {
        out.push("<");
        at = open + 1;
        continue;
      }
      const start = until(open, ">");
      if (start.endsWith("/")) continue;
      const inner = until(at, `</${tag}`);
      until(at, ">");
      const href = tag === "svg" ? /<(?:\w+:)?image\s([^>]*)/i.exec(inner)?.[1] : undefined;
      const src = href && attrOf(href, "(?:xlink:)?href");
      if (src) out.push(`<img src="${escapeHtml(src)}"/>`);
    }
  }
  if (at < html.length) out.push(html.slice(at));
  return out.join("");
}

/** HTML naar blokken: een verdraagzame tokenizer, geen volledige parser. */
export function htmlToBlocks(html: string, find?: FindImage): Block[] {
  const src = textParts(html);
  const blocks: Block[] = [];
  let cur: Block | null = null;
  const lists: ("ul" | "ol")[] = [];
  let quote = 0;
  let pre = 0;
  let b = 0;
  let i = 0;
  let code = 0;
  let href: string | undefined;
  let cell = 0;

  const close = () => {
    if (cur) {
      if (cur.kind !== "pre") {
        // Witruimte aan het begin en eind weg
        if (cur.runs.length) cur.runs[0].text = cur.runs[0].text.replace(/^\s+/, "");
        if (cur.runs.length) cur.runs[cur.runs.length - 1].text = cur.runs[cur.runs.length - 1].text.replace(/\s+$/, "");
        cur.runs = cur.runs.filter((r) => r.text);
      }
      if (cur.runs.length || cur.kind === "hr") blocks.push(cur);
    }
    cur = null;
  };
  const open = (kind: BlockKind) => {
    close();
    cur = { kind: quote && kind === "p" ? "quote" : kind, runs: [] };
    cell = 0;
  };
  const text = (raw: string) => {
    let t = decodeEntities(raw);
    if (!pre) t = t.replace(/\s+/g, " ");
    if (!t) return;
    if (!cur) {
      if (!t.trim()) return;
      open(pre ? "pre" : "p");
    }
    const run: Run = { text: t };
    if (b) run.b = true;
    if (i) run.i = true;
    if (code && !pre) run.code = true;
    if (href) run.href = href;
    const last = cur!.runs[cur!.runs.length - 1];
    if (last && last.b === run.b && last.i === run.i && last.code === run.code && last.href === run.href) last.text += t;
    else cur!.runs.push(run);
  };

  const re = /<(\/?)([a-zA-Z][\w:-]*)([^>]*?)(\/?)>|([^<]+)/g;
  for (let m = re.exec(src); m; m = re.exec(src)) {
    if (m[5] !== undefined) {
      text(m[5]);
      continue;
    }
    const end = m[1] === "/";
    const tag = m[2].toLowerCase().replace(/^.*:/, "");
    const attrs = m[3];
    const selfClose = m[4] === "/";
    if (tag in BLOCK_TAGS) {
      if (end) {
        close();
        if (tag === "pre") pre = Math.max(0, pre - 1);
      } else {
        open(BLOCK_TAGS[tag]);
        if (tag === "pre") pre++;
        if (selfClose) close();
      }
      continue;
    }
    switch (tag) {
      case "ul":
      case "ol":
        if (end) lists.pop();
        else lists.push(tag);
        close();
        break;
      case "li":
        if (end) close();
        else open(lists[lists.length - 1] === "ol" ? "oli" : "li");
        break;
      case "blockquote":
        close();
        quote += end ? -1 : 1;
        quote = Math.max(0, quote);
        break;
      case "hr":
        close();
        blocks.push({ kind: "hr", runs: [] });
        break;
      case "br":
        text(pre ? "\n" : "\n");
        if (cur && !pre) (cur as Block).runs[(cur as Block).runs.length - 1].text = (cur as Block).runs[(cur as Block).runs.length - 1].text.replace(/ ?\n ?$/, "\n");
        break;
      case "td":
      case "th":
        if (!end && cell++ > 0) text(" | ");
        if (!end && tag === "th") b += 1;
        if (end && tag === "th") b = Math.max(0, b - 1);
        break;
      case "b":
      case "strong":
        b = Math.max(0, b + (end ? -1 : 1));
        break;
      case "i":
      case "em":
      case "cite":
        i = Math.max(0, i + (end ? -1 : 1));
        break;
      case "code":
      case "tt":
      case "kbd":
        code = Math.max(0, code + (end ? -1 : 1));
        break;
      case "a": {
        if (end) href = undefined;
        else {
          const h = /href\s*=\s*("([^"]*)"|'([^']*)')/i.exec(attrs);
          const url = decodeEntities(h?.[2] ?? h?.[3] ?? "");
          href = /^(https?:|mailto:)/i.test(url) ? url : undefined;
        }
        break;
      }
      case "img": {
        const alt = attrOf(attrs, "alt");
        const key = find?.(attrOf(attrs, "src") ?? "") ?? null;
        if (key) {
          const kind: BlockKind = (cur as Block | null)?.kind ?? "p";
          close();
          blocks.push({ kind: "img", runs: alt ? [{ text: alt }] : [], src: key });
          // De tekst na de afbeelding hoort nog bij dezelfde alinea
          if (kind !== "p") open(kind);
        } else if (alt) text(`[${alt}]`);
        break;
      }
      default:
        break;
    }
  }
  close();
  return blocks;
}

function titleOf(html: string): string {
  return decodeEntities(/<title[^>]*>([^<]*)/i.exec(html)?.[1].trim() ?? "");
}

// --- de andere formaten lezen ---

export function txtToBlocks(text: string): Block[] {
  return text
    .replace(/\r\n?/g, "\n")
    .split(/\n\s*\n/)
    .map((p) => p.trim())
    .filter(Boolean)
    .map((p) => ({ kind: "p" as const, runs: [{ text: p }] }));
}

function attr(xml: string, name: string): string | null {
  return new RegExp(`${name}\\s*=\\s*"([^"]*)"`).exec(xml)?.[1] ?? null;
}

/** Word: word/document.xml (koppen volgens de stijl, vet/schuin per stuk, lijsten via numPr). */
export function docxXmlToBlocks(xml: string, find?: FindImage): Block[] {
  const blocks: Block[] = [];
  for (const p of xml.match(/<w:p[ >][\s\S]*?<\/w:p>|<w:p\/>/g) ?? []) {
    const style = /<w:pStyle w:val="([^"]+)"/.exec(p)?.[1] ?? "";
    let kind: BlockKind = "p";
    const h = /^(heading|kop|titel|title|berschrift)\s*(\d)?$/i.exec(style.replace(/[-_ ]/g, ""));
    if (h) kind = !h[2] || h[2] === "1" ? "h1" : h[2] === "2" ? "h2" : "h3";
    else if (/quote|citaat/i.test(style)) kind = "quote";
    else if (/<w:numPr>/.test(p) || /list/i.test(style)) kind = "li";
    const runs: Run[] = [];
    for (const r of p.match(/<w:r[ >][\s\S]*?<\/w:r>/g) ?? []) {
      const props = /<w:rPr>([\s\S]*?)<\/w:rPr>/.exec(r)?.[1] ?? "";
      const on = (tag: string) => new RegExp(`<w:${tag}(\\s*/>|\\s+w:val="(1|true|on)")`).test(props);
      let t = "";
      for (const piece of r.match(/<w:t(?:\s[^>]*)?>[\s\S]*?<\/w:t>|<w:tab\/>|<w:br\/>/g) ?? []) {
        if (piece === "<w:tab/>") t += "\t";
        else if (piece === "<w:br/>") t += "\n";
        else t += decodeEntities(piece.slice(piece.indexOf(">") + 1, piece.lastIndexOf("<")));
      }
      if (!t) continue;
      const run: Run = { text: t };
      if (on("b")) run.b = true;
      if (on("i")) run.i = true;
      runs.push(run);
    }
    if (runs.length) blocks.push({ kind, runs });
    for (const m of p.matchAll(/<a:blip\b[^>]*r:embed="([^"]+)"/g)) {
      const key = find?.(m[1]);
      if (key) blocks.push({ kind: "img", runs: [], src: key });
    }
  }
  return blocks;
}

/** FB2 (FictionBook, XML): de secties met hun titels, alinea's, nadruk. */
export function fb2ToDoc(xml: string): Doc {
  const info = /<title-info>([\s\S]*?)<\/title-info>/.exec(xml)?.[1] ?? "";
  const title = decodeEntities(/<book-title>([\s\S]*?)<\/book-title>/.exec(info)?.[1].trim() ?? "");
  const authorXml = /<author>([\s\S]*?)<\/author>/.exec(info)?.[1] ?? "";
  const author = ["first-name", "middle-name", "last-name"]
    .map((k) => new RegExp(`<${k}>([\\s\\S]*?)</${k}>`).exec(authorXml)?.[1].trim())
    .filter(Boolean)
    .map((s) => decodeEntities(s as string))
    .join(" ");
  const pics = new Pictures();
  for (const m of xml.matchAll(/<binary\b([^>]*)>([\s\S]*?)<\/binary>/g)) pics.add(attrOf(m[1], "id") ?? "", fromBase64(m[2]));
  const cover = /<coverpage>[\s\S]*?href="#([^"]*)"/.exec(info)?.[1];
  const body = (xml.match(/<body(?![^>]*name="notes")[^>]*>[\s\S]*?<\/body>/g) ?? []).join("");
  // Titels naar koppen volgens de diepte van de sectie
  let depth = 0;
  const html = body.replace(/<(\/?)section\b[^>]*>|<title>([\s\S]*?)<\/title>/g, (_m, end: string, inner: string | undefined) => {
    if (inner !== undefined) {
      const tag = depth <= 1 ? "h1" : depth === 2 ? "h2" : "h3";
      return `<${tag}>${inner.replace(/<\/?p>/g, " ")}</${tag}>`;
    }
    depth += end ? -1 : 1;
    return "";
  })
    .replace(/<(\/?)emphasis>/g, "<$1em>")
    .replace(/<(\/?)subtitle>/g, "<$1h3>")
    .replace(/<(\/?)cite>/g, "<$1blockquote>")
    .replace(/<(\/?)epigraph>/g, "<$1blockquote>")
    .replace(/<image\b[^>]*href="#([^"]*)"[^>]*>/g, '<img src="$1"/>')
    .replace(/<a [^>]*l:href="([^"]*)"[^>]*>/g, '<a href="$1">');
  const blocks = htmlToBlocks(html, (src) => (pics.map.has(src) ? src : null));
  return withPictures({ title, author, blocks }, pics, cover);
}

/** Alleen de velden zetten als er iets is: een boek zonder afbeeldingen blijft klein. */
function withPictures(d: Doc, pics: Pictures, cover?: string | null): Doc {
  if (pics.map.size) d.images = pics.map;
  if (cover && pics.map.has(cover)) d.cover = cover;
  return d;
}

/** Een Kindle-boek: hoofdstukken zonder kop beginnen na een paginasprong. */
export function mobiToDoc(book: MobiBook): Doc {
  const pics = new Pictures();
  const find: FindImage = (src) => pics.add(src, book.images.get(src));
  const pages = book.html.split(/<mbp:pagebreak\b[^>]*>/i).map((p) => htmlToBlocks(p, find));
  if (!pages.some((p) => p.some((b) => b.kind === "h1" || b.kind === "h2"))) {
    for (const p of pages) {
      const first = p.find((b) => b.kind !== "img");
      if (pages.length < 2 || first?.kind !== "p" || plain(first).length > 80) continue;
      first.kind = "h1";
      first.runs = [{ text: plain(first) }]; // vet hoort al bij een kop
    }
  }
  if (book.cover) find(book.cover);
  return withPictures({ title: book.title, author: book.author, blocks: pages.flat() }, pics, book.cover);
}

function dirOf(path: string): string {
  const i = path.lastIndexOf("/");
  return i < 0 ? "" : path.slice(0, i + 1);
}

function resolve(base: string, href: string): string {
  const parts = (base + decodeURIComponent(href.split("#")[0])).split("/");
  const out: string[] = [];
  for (const p of parts) {
    if (p === "..") out.pop();
    else if (p !== "." && p !== "") out.push(p);
  }
  return out.join("/");
}

/** EPUB: de hoofdstukken in de volgorde van de spine. */
export async function epubToDoc(bytes: Uint8Array): Promise<Doc> {
  const files = await readZip(bytes);
  const text = (name: string) => {
    const f = files.get(name);
    return f ? dec.decode(f) : null;
  };
  const container = text("META-INF/container.xml") ?? "";
  const opfPath = attr(container, "full-path") ?? [...files.keys()].find((n) => n.endsWith(".opf")) ?? "";
  const opf = text(opfPath) ?? "";
  const base = dirOf(opfPath);
  const manifest = new Map<string, string>();
  const pics = new Pictures();
  const find = (path: string) => pics.add(path, files.get(path));
  let cover: string | null = null;
  const coverId = attrOf(/<(?:opf:)?meta\s[^>]*name="cover"[^>]*>/.exec(opf)?.[0] ?? "", "content");
  for (const item of opf.match(/<(?:opf:)?item\s[^>]*>/g) ?? []) {
    const id = attr(item, "id");
    const href = attr(item, "href");
    if (id && href) manifest.set(id, href);
    if (href && (id === coverId || /\bcover-image\b/.test(attr(item, "properties") ?? ""))) cover = find(resolve(base, decodeEntities(href)));
  }
  const blocks: Block[] = [];
  for (const ref of opf.match(/<(?:opf:)?itemref\s[^>]*>/g) ?? []) {
    const href = manifest.get(attr(ref, "idref") ?? "");
    const path = href ? resolve(base, decodeEntities(href)) : "";
    const page = path ? text(path) : null;
    if (page) blocks.push(...htmlToBlocks(page, (src) => (/^[a-z]+:/i.test(src) ? null : find(resolve(dirOf(path), src)))));
  }
  const title = decodeEntities(/<dc:title[^>]*>([\s\S]*?)<\/dc:title>/.exec(opf)?.[1].trim() ?? "");
  const author = decodeEntities(/<dc:creator[^>]*>([\s\S]*?)<\/dc:creator>/.exec(opf)?.[1].trim() ?? "");
  return withPictures({ title, author, blocks }, pics, cover);
}

/** The picture behind a data: address in HTML, kept once. */
function dataPicture(pics: Pictures, src: string): string | null {
  const data = /^data:image\/[^;,]+;base64,([\s\S]*)$/i.exec(src)?.[1];
  return data ? pics.add(`${data.length}:${data.slice(-64)}`, fromBase64(data)) : null;
}

/** A saved e-mail: the subject as the title, who it is from and to and when, then the body
 *  (the HTML when the mail has it, else the plain text) and the names of the attachments.
 *  Pictures the mail carries along are shown; pictures on the internet are not fetched. */
export function emlToDoc(bytes: Uint8Array, stem = ""): Doc {
  const mail = readEml(bytes);
  if (!mail.subject && !mail.from && !mail.to && !mail.date) throw new Error(say("geen e-mail", "not an e-mail"));
  const pics = new Pictures();
  const shown = new Set<string>();
  const find: FindImage = (src) => {
    const id = /^cid:(.+)$/i.exec(src.trim())?.[1];
    if (id === undefined) return dataPicture(pics, src);
    const key = mail.inline.has(id) ? id : decodeURIComponent(id.replace(/%(?![0-9A-Fa-f]{2})/g, "%25"));
    const picture = mail.inline.get(key);
    const added = picture ? pics.add(`cid:${key}`, picture.data) : null;
    if (added) shown.add(key);
    return added;
  };
  // A heading in a mail is no chapter: one level down, so the subject stays the only title
  const down: Partial<Record<BlockKind, BlockKind>> = { h1: "h2", h2: "h3" };
  const body = (mail.html !== null ? htmlToBlocks(mail.html, find) : txtToBlocks(mail.text ?? "")).map((b) => ({ ...b, kind: down[b.kind] ?? b.kind }));
  const head: Run[] = [];
  const lines: [string, string][] = [
    [say("Van", "From"), mail.from],
    [say("Aan", "To"), mail.to],
    ["Cc", mail.cc],
    [say("Datum", "Date"), mail.date],
  ];
  for (const [label, value] of lines) {
    if (value) head.push({ text: `${head.length ? "\n" : ""}${label}: `, b: true }, { text: value });
  }
  // A picture with an id that the text does not show is an attachment like any other
  const files = [...mail.attachments, ...[...mail.inline].filter(([id]) => !shown.has(id)).map(([id, p]) => p.name || id)];
  const blocks: Block[] = [
    { kind: "h1", runs: [{ text: mail.subject || stem || say("(geen onderwerp)", "(no subject)") }] },
    ...(head.length ? [{ kind: "p" as const, runs: head }] : []),
    { kind: "hr", runs: [] },
    ...body,
  ];
  if (files.length) {
    blocks.push({ kind: "hr", runs: [] }, { kind: "p", runs: [{ text: `${say("Bijlagen", "Attachments")}: `, b: true }, { text: files.join(", ") }] });
  }
  return withPictures({ title: mail.subject || stem, author: mail.from, blocks }, pics);
}

/** Een bestand lezen in het gekozen formaat. */
export async function readDoc(format: InFormat, bytes: Uint8Array, name = ""): Promise<Doc> {
  const stem = name.replace(/\.[^.]+$/, "");
  switch (format) {
    case "epub": {
      const d = await epubToDoc(bytes);
      return { ...d, title: d.title || stem };
    }
    case "mobi": {
      const d = mobiToDoc(readMobi(bytes));
      return { ...d, title: d.title || stem };
    }
    case "docx": {
      const files = await readZip(bytes);
      const xml = files.get("word/document.xml");
      if (!xml) throw new Error(say("geen document.xml", "no document.xml"));
      const core = files.get("docProps/core.xml");
      const coreXml = core ? dec.decode(core) : "";
      const rels = files.get("word/_rels/document.xml.rels");
      const targets = new Map((rels ? dec.decode(rels) : "").match(/<Relationship\s[^>]*>/g)?.map((r) => [attrOf(r, "Id") ?? "", attrOf(r, "Target") ?? ""]));
      const pics = new Pictures();
      const find: FindImage = (id) => {
        const target = targets.get(id);
        const path = target ? resolve(target.startsWith("/") ? "" : "word/", target) : "";
        return pics.add(path, files.get(path));
      };
      const d: Doc = {
        title: decodeEntities(/<dc:title>([\s\S]*?)<\/dc:title>/.exec(coreXml)?.[1] ?? "") || stem,
        author: decodeEntities(/<dc:creator>([\s\S]*?)<\/dc:creator>/.exec(coreXml)?.[1] ?? ""),
        blocks: docxXmlToBlocks(dec.decode(xml), find),
      };
      return withPictures(d, pics);
    }
    case "fb2": {
      const d = fb2ToDoc(dec.decode(bytes));
      return { ...d, title: d.title || stem };
    }
    case "html": {
      const html = dec.decode(bytes);
      const pics = new Pictures();
      const blocks = htmlToBlocks(html, (src) => dataPicture(pics, src));
      return withPictures({ title: titleOf(html) || stem, author: "", blocks }, pics);
    }
    case "eml":
      return emlToDoc(bytes, stem);
    case "md": {
      const md = dec.decode(bytes);
      return { title: /^#\s+(.+)$/m.exec(md)?.[1].trim() || stem, author: "", blocks: htmlToBlocks(markdownToHtml(md)) };
    }
    default:
      return { title: stem, author: "", blocks: txtToBlocks(dec.decode(bytes)) };
  }
}

// --- schrijven ---

function runsHtml(runs: readonly Run[], xhtml = false): string {
  return runs
    .map((r) => {
      let s = escapeHtml(r.text).replace(/\n/g, xhtml ? "<br/>" : "<br>");
      if (r.code) s = `<code>${s}</code>`;
      if (r.i) s = `<em>${s}</em>`;
      if (r.b) s = `<strong>${s}</strong>`;
      if (r.href) s = `<a href="${escapeHtml(r.href)}">${s}</a>`;
      return s;
    })
    .join("");
}

/** Zonder adres voor een afbeelding komt haar omschrijving in de plaats. */
export function blocksToHtml(blocks: readonly Block[], xhtml = false, link?: (key: string) => string | null): string {
  const out: string[] = [];
  let list: "ul" | "ol" | null = null;
  for (const b of blocks) {
    const want = b.kind === "li" ? "ul" : b.kind === "oli" ? "ol" : null;
    if (list !== want) {
      if (list) out.push(`</${list}>`);
      if (want) out.push(`<${want}>`);
      list = want;
    }
    const inner = runsHtml(b.runs, xhtml);
    if (b.kind === "li" || b.kind === "oli") out.push(`<li>${inner}</li>`);
    else if (b.kind === "hr") out.push(xhtml ? "<hr/>" : "<hr>");
    else if (b.kind === "img") {
      const attrs = link?.(b.src ?? "");
      if (attrs) out.push(`<p><img ${attrs} alt="${escapeHtml(plain(b))}"${xhtml ? "/" : ""}></p>`);
      else if (plain(b)) out.push(`<p>[${inner}]</p>`);
    } else if (b.kind === "quote") out.push(`<blockquote><p>${inner}</p></blockquote>`);
    else if (b.kind === "pre") out.push(`<pre>${escapeHtml(plain(b))}</pre>`);
    else out.push(`<${b.kind}>${inner}</${b.kind}>`);
  }
  if (list) out.push(`</${list}>`);
  return out.join("\n");
}

export function docToHtml(d: Doc): string {
  const link = (key: string) => {
    const p = d.images?.get(key);
    return p ? `style="max-width:100%" src="data:${p.mime};base64,${toBase64(p.data)}"` : null;
  };
  return `<!doctype html>\n<html><head><meta charset="utf-8"><title>${escapeHtml(d.title)}</title></head><body>\n${blocksToHtml(d.blocks, false, link)}\n</body></html>\n`;
}

function mdRuns(runs: readonly Run[]): string {
  return runs
    .map((r) => {
      if (r.code) return `\`${r.text}\``;
      let s = r.text.replace(/([\\`*_[\]])/g, "\\$1").replace(/\n/g, "  \n");
      const lead = /^\s*/.exec(s)?.[0] ?? "";
      const trail = /\s*$/.exec(s)?.[0] ?? "";
      s = s.trim();
      if (!s) return lead + trail;
      if (r.i) s = `*${s}*`;
      if (r.b) s = `**${s}**`;
      if (r.href) s = `[${s}](${r.href})`;
      return lead + s + trail;
    })
    .join("");
}

export function docToMarkdown(d: Doc): string {
  const out: string[] = [];
  let n = 0;
  let prev: BlockKind | null = null;
  for (const b of d.blocks) {
    if (b.kind === "img" && !plain(b)) continue;
    n = b.kind === "oli" ? (prev === "oli" ? n + 1 : 1) : 0;
    const t = mdRuns(b.runs);
    const line =
      b.kind === "h1" ? `# ${t}` : b.kind === "h2" ? `## ${t}` : b.kind === "h3" ? `### ${t}` : b.kind === "li" ? `- ${t}` : b.kind === "oli" ? `${n}. ${t}` : b.kind === "quote" ? `> ${t}` : b.kind === "pre" ? `\`\`\`\n${plain(b)}\n\`\`\`` : b.kind === "hr" ? "---" : b.kind === "img" ? `\\[${t}\\]` : t;
    const tight = (b.kind === "li" || b.kind === "oli") && (prev === "li" || prev === "oli");
    out.push(tight ? `\n${line}` : `${out.length ? "\n\n" : ""}${line}`);
    prev = b.kind;
  }
  return `${out.join("")}\n`;
}

export function docToText(d: Doc): string {
  return `${d.blocks
    .filter((b) => b.kind !== "img" || plain(b))
    .map((b) => (b.kind === "img" ? `[${plain(b)}]` : b.kind === "hr" ? "* * *" : b.kind === "li" || b.kind === "oli" ? `• ${plain(b)}` : plain(b)))
    .join("\n\n")}\n`;
}

const x = (s: string) => escapeHtml(s.replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, ""));

/** In hoofdstukken knippen bij de grootste kop die voorkomt. */
export function chapters(d: Doc): { title: string; blocks: Block[] }[] {
  const level: BlockKind | undefined = (["h1", "h2"] as const).find((k) => d.blocks.filter((b) => b.kind === k).length >= 1);
  const out: { title: string; blocks: Block[] }[] = [];
  for (const b of d.blocks) {
    if ((level && b.kind === level) || !out.length) out.push({ title: level && b.kind === level ? plain(b) : d.title, blocks: [] });
    out[out.length - 1].blocks.push(b);
  }
  return out.length ? out : [{ title: d.title, blocks: [] }];
}

function uuid(): string {
  return crypto.randomUUID();
}

const EXT: Record<string, string> = { "image/jpeg": "jpg", "image/png": "png", "image/gif": "gif", "image/webp": "webp", "image/svg+xml": "svg" };

export async function docToEpub(d: Doc, lang = "nl"): Promise<Uint8Array> {
  const pics = [...(d.images ?? [])].map(([key, p], i) => ({ key, ...p, id: `img${i + 1}`, href: `images/${i + 1}.${EXT[p.mime]}` }));
  const link = (key: string) => {
    const p = pics.find((q) => q.key === key);
    return p ? `src="${p.href}"` : null;
  };
  const coverId = pics.find((p) => p.key === d.cover)?.id;
  const id = `urn:uuid:${uuid()}`;
  const chs = chapters(d);
  const page = (title: string, body: string) =>
    `<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="${lang}" lang="${lang}"><head><meta charset="utf-8"/><title>${x(title)}</title><link rel="stylesheet" href="style.css"/></head><body>\n${body}\n</body></html>\n`;
  const files: ZipEntry[] = [
    { name: "mimetype", data: enc.encode("application/epub+zip"), store: true },
    {
      name: "META-INF/container.xml",
      data: enc.encode('<?xml version="1.0" encoding="UTF-8"?>\n<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>\n'),
    },
    { name: "OEBPS/style.css", data: enc.encode("body{font-family:serif;line-height:1.5}h1,h2,h3{font-family:sans-serif}pre{white-space:pre-wrap}blockquote{margin-left:1.5em;font-style:italic}img{max-width:100%}\n") },
  ];
  chs.forEach((c, i) => files.push({ name: `OEBPS/h${i + 1}.xhtml`, data: enc.encode(page(c.title, blocksToHtml(c.blocks, true, link))) }));
  for (const p of pics) files.push({ name: `OEBPS/${p.href}`, data: p.data, store: p.mime !== "image/svg+xml" });
  const nav = chs.map((c, i) => `<li><a href="h${i + 1}.xhtml">${x(c.title || `${i + 1}`)}</a></li>`).join("");
  files.push({ name: "OEBPS/nav.xhtml", data: enc.encode(page(d.title, `<nav epub:type="toc" id="toc"><h1>${x(d.title)}</h1><ol>${nav}</ol></nav>`)) });
  const ncx = chs.map((c, i) => `<navPoint id="n${i + 1}" playOrder="${i + 1}"><navLabel><text>${x(c.title || `${i + 1}`)}</text></navLabel><content src="h${i + 1}.xhtml"/></navPoint>`).join("");
  files.push({
    name: "OEBPS/toc.ncx",
    data: enc.encode(`<?xml version="1.0" encoding="UTF-8"?>\n<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head><meta name="dtb:uid" content="${id}"/></head><docTitle><text>${x(d.title)}</text></docTitle><navMap>${ncx}</navMap></ncx>\n`),
  });
  const modified = new Date().toISOString().replace(/\.\d+Z$/, "Z");
  const items = chs.map((_, i) => `<item id="h${i + 1}" href="h${i + 1}.xhtml" media-type="application/xhtml+xml"/>`).join("");
  const images = pics.map((p) => `<item id="${p.id}" href="${p.href}" media-type="${p.mime}"${p.id === coverId ? ' properties="cover-image"' : ""}/>`).join("");
  const spine = chs.map((_, i) => `<itemref idref="h${i + 1}"/>`).join("");
  files.push({
    name: "OEBPS/content.opf",
    data: enc.encode(
      `<?xml version="1.0" encoding="UTF-8"?>\n<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="${lang}"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="bookid">${id}</dc:identifier><dc:title>${x(d.title || "Boek")}</dc:title>${d.author ? `<dc:creator>${x(d.author)}</dc:creator>` : ""}<dc:language>${lang}</dc:language><meta property="dcterms:modified">${modified}</meta>${coverId ? `<meta name="cover" content="${coverId}"/>` : ""}</metadata><manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/><item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/><item id="css" href="style.css" media-type="text/css"/>${items}${images}</manifest><spine toc="ncx">${spine}</spine></package>\n`,
    ),
  });
  return writeZip(files);
}

const STYLES = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:pPr><w:spacing w:after="120"/></w:pPr><w:rPr><w:sz w:val="22"/></w:rPr></w:style><w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="360"/><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:sz w:val="36"/></w:rPr></w:style><w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="240"/><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:sz w:val="30"/></w:rPr></w:style><w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:pPr><w:keepNext/><w:outlineLvl w:val="2"/></w:pPr><w:rPr><w:b/><w:sz w:val="26"/></w:rPr></w:style><w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/><w:basedOn w:val="Normal"/><w:pPr><w:ind w:left="720"/></w:pPr><w:rPr><w:i/></w:rPr></w:style><w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/><w:basedOn w:val="Normal"/><w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:style><w:style w:type="paragraph" w:styleId="Code"><w:name w:val="Code"/><w:basedOn w:val="Normal"/><w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/><w:sz w:val="20"/></w:rPr></w:style></w:styles>`;

function docxRuns(runs: readonly Run[]): string {
  return runs
    .map((r) => {
      const props = `${r.b ? "<w:b/>" : ""}${r.i ? "<w:i/>" : ""}${r.code ? '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/>' : ""}${r.href ? '<w:color w:val="0563C1"/><w:u w:val="single"/>' : ""}`;
      const pieces = r.text.split("\n").map((t) => `<w:t xml:space="preserve">${x(t)}</w:t>`);
      return `<w:r>${props ? `<w:rPr>${props}</w:rPr>` : ""}${pieces.join("<w:br/>")}</w:r>`;
    })
    .join("");
}

/** Een afbeelding op haar eigen regel, hooguit zo breed en hoog als het vlak met tekst (A4). */
function docxImage(id: string, n: number, alt: string, [w, h]: [number, number]): string {
  const EMU = 9525; // per pixel, bij 96 per inch
  const scale = Math.min(1, 600 / w, 900 / h);
  const size = `cx="${Math.max(1, Math.round(w * scale * EMU))}" cy="${Math.max(1, Math.round(h * scale * EMU))}"`;
  const A = "http://schemas.openxmlformats.org/drawingml/2006";
  return `<w:p><w:r><w:drawing><wp:inline xmlns:wp="${A}/wordprocessingDrawing"><wp:extent ${size}/><wp:docPr id="${n}" name="Image ${n}" descr="${x(alt)}"/><a:graphic xmlns:a="${A}/main"><a:graphicData uri="${A}/picture"><pic:pic xmlns:pic="${A}/picture"><pic:nvPicPr><pic:cNvPr id="${n}" name="Image ${n}"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:embed="${id}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill><pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext ${size}/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>`;
}

export async function docToDocx(d: Doc): Promise<Uint8Array> {
  const STYLE: Partial<Record<BlockKind, string>> = { h1: "Heading1", h2: "Heading2", h3: "Heading3", quote: "Quote", li: "ListParagraph", oli: "ListParagraph", pre: "Code" };
  let n = 0;
  let prev: BlockKind | null = null;
  const pics = [...(d.images ?? [])].flatMap(([key, p], i) => {
    const size = imageSize(p);
    return size && size[0] && size[1] ? [{ key, data: p.data, size, id: `rIdImg${i + 1}`, file: `media/image${i + 1}.${EXT[p.mime]}` }] : [];
  });
  let drawn = 0;
  const paras = d.blocks.map((b) => {
    if (b.kind === "img") {
      const p = pics.find((q) => q.key === b.src);
      return p ? docxImage(p.id, ++drawn, plain(b), p.size) : plain(b) ? `<w:p>${docxRuns([{ text: `[${plain(b)}]` }])}</w:p>` : "";
    }
    if (b.kind === "hr") return '<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:t>* * *</w:t></w:r></w:p>';
    n = b.kind === "oli" ? (prev === "oli" ? n + 1 : 1) : 0;
    prev = b.kind;
    const style = STYLE[b.kind];
    const lead = b.kind === "li" ? "•\t" : b.kind === "oli" ? `${n}.\t` : "";
    const runs = b.kind === "pre" ? [{ text: plain(b) }] : b.runs;
    return `<w:p>${style ? `<w:pPr><w:pStyle w:val="${style}"/></w:pPr>` : ""}${lead ? `<w:r><w:t xml:space="preserve">${lead}</w:t></w:r>` : ""}${docxRuns(runs)}</w:p>`;
  });
  const W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
  const doc = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="${W}"><w:body>${paras.join("")}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr></w:body></w:document>`;
  const rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
  const core = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>${x(d.title)}</dc:title>${d.author ? `<dc:creator>${x(d.author)}</dc:creator>` : ""}</cp:coreProperties>`;
  return writeZip([
    {
      name: "[Content_Types].xml",
      data: enc.encode(
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Default Extension="jpg" ContentType="image/jpeg"/><Default Extension="png" ContentType="image/png"/><Default Extension="gif" ContentType="image/gif"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/><Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>',
      ),
    },
    {
      name: "_rels/.rels",
      data: enc.encode(
        `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="${rel}/officeDocument" Target="word/document.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>`,
      ),
    },
    {
      name: "word/_rels/document.xml.rels",
      data: enc.encode(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="${rel}/styles" Target="styles.xml"/>${pics.map((p) => `<Relationship Id="${p.id}" Type="${rel}/image" Target="${p.file}"/>`).join("")}</Relationships>`),
    },
    { name: "word/document.xml", data: enc.encode(doc) },
    ...pics.map((p) => ({ name: `word/${p.file}`, data: p.data, store: true })),
    { name: "word/styles.xml", data: enc.encode(STYLES) },
    { name: "docProps/core.xml", data: enc.encode(core) },
  ]);
}

function fb2Runs(runs: readonly Run[]): string {
  return runs
    .map((r) => {
      let s = x(r.text.replace(/\n/g, " "));
      if (r.i) s = `<emphasis>${s}</emphasis>`;
      if (r.b) s = `<strong>${s}</strong>`;
      if (r.code) s = `<code>${s}</code>`;
      return s;
    })
    .join("");
}

export function docToFb2(d: Doc, lang = "nl"): string {
  const chs = chapters(d);
  // FB2 kent alleen JPEG en PNG
  const pics = [...(d.images ?? [])].filter(([, p]) => p.mime === "image/jpeg" || p.mime === "image/png").map(([key, p], i) => ({ key, ...p, id: `img${i + 1}.${EXT[p.mime]}` }));
  const picId = (key?: string) => pics.find((p) => p.key === key)?.id;
  const cover = picId(d.cover);
  const [first, ...rest] = d.author.trim().split(/\s+/).filter(Boolean);
  const author = d.author.trim() ? `<author><first-name>${x(first ?? "")}</first-name><last-name>${x(rest.join(" "))}</last-name></author>` : "<author><nickname>-</nickname></author>";
  const sections = chs
    .map((c) => {
      const inner = c.blocks
        .map((b, i) => {
          if (i === 0 && (b.kind === "h1" || b.kind === "h2") && plain(b) === c.title) return `<title><p>${fb2Runs(b.runs)}</p></title>`;
          if (b.kind === "hr") return "<empty-line/>";
          if (b.kind === "img") {
            const id = picId(b.src);
            return id ? `<image l:href="#${id}"/>` : plain(b) ? `<p>[${fb2Runs(b.runs)}]</p>` : "";
          }
          if (b.kind === "h1" || b.kind === "h2" || b.kind === "h3") return `<subtitle>${fb2Runs(b.runs)}</subtitle>`;
          if (b.kind === "quote") return `<cite><p>${fb2Runs(b.runs)}</p></cite>`;
          const lead = b.kind === "li" ? "• " : "";
          return `<p>${lead}${fb2Runs(b.runs)}</p>`;
        })
        .join("\n");
      return `<section>\n${inner || "<empty-line/>"}\n</section>`;
    })
    .join("\n");
  return `<?xml version="1.0" encoding="UTF-8"?>\n<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink"><description><title-info><genre>prose</genre>${author}<book-title>${x(d.title || "Boek")}</book-title>${cover ? `<coverpage><image l:href="#${cover}"/></coverpage>` : ""}<lang>${lang}</lang></title-info><document-info><author><nickname>platform</nickname></author><id>${uuid()}</id><version>1.0</version></document-info></description><body>\n${sections}\n</body>${pics.map((p) => `<binary id="${p.id}" content-type="${p.mime}">${toBase64(p.data)}</binary>`).join("")}</FictionBook>\n`;
}

/** Een Kindle toont in MOBI alleen JPEG en GIF zeker; de browser maakt van de rest JPEG. */
async function toJpeg(p: Picture): Promise<Uint8Array | null> {
  if (p.mime === "image/jpeg" || p.mime === "image/gif") return p.data;
  if (typeof document === "undefined") return p.mime === "image/png" ? p.data : null;
  const url = URL.createObjectURL(new Blob([p.data as BlobPart], { type: p.mime }));
  try {
    const img = new Image();
    img.src = url;
    await img.decode();
    const canvas = document.createElement("canvas");
    canvas.width = img.naturalWidth || 800;
    canvas.height = img.naturalHeight || 800;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", 0.9));
    return blob && new Uint8Array(await blob.arrayBuffer());
  } catch {
    return null;
  } finally {
    URL.revokeObjectURL(url);
  }
}

export async function docToMobi(d: Doc, lang = "nl", convert = toJpeg): Promise<Uint8Array> {
  const images: Uint8Array[] = [];
  const index = new Map<string, number>();
  for (const [key, p] of d.images ?? []) {
    const data = await convert(p);
    if (data) index.set(key, images.push(data));
  }
  const link = (key: string) => {
    const n = index.get(key);
    return n ? `recindex="${String(n).padStart(5, "0")}"` : null;
  };
  const cover = d.cover ? index.get(d.cover) : undefined;
  return writeMobi({
    title: d.title || "Boek",
    author: d.author,
    lang,
    chapters: chapters(d).map((c) => ({ title: c.title, html: blocksToHtml(c.blocks, true, link) })),
    images,
    cover: cover && cover - 1,
    escape: x,
  });
}

export const MIME: Record<OutFormat, string> = {
  epub: "application/epub+zip",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  fb2: "application/x-fictionbook+xml",
  mobi: "application/x-mobipocket-ebook",
  md: "text/markdown",
  html: "text/html",
  txt: "text/plain",
};

/** Een document schrijven in het gekozen formaat. */
export async function writeDoc(d: Doc, format: OutFormat, lang = "nl"): Promise<Uint8Array> {
  switch (format) {
    case "epub":
      return docToEpub(d, lang);
    case "mobi":
      return docToMobi(d, lang);
    case "docx":
      return docToDocx(d);
    case "fb2":
      return enc.encode(docToFb2(d, lang));
    case "md":
      return enc.encode(docToMarkdown(d));
    case "html":
      return enc.encode(docToHtml(d));
    default:
      return enc.encode(docToText(d));
  }
}
