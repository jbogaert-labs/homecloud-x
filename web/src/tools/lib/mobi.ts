// Kindle-boeken (MOBI, AZW en AZW3 zonder kopieerbeveiliging) lezen en MOBI schrijven, eigen code
// in de browser. Een MOBI is een Palm-database: record 0 is de kop, daarna de tekst in stukken van
// 4096 bytes (gecomprimeerd), daarna de afbeeldingen. AZW3 (KF8) heeft dezelfde bouw met andere
// HTML. We schrijven MOBI 6: dat leest elke Kindle, ook via de USB-kabel.

import { say } from "./say";

export interface MobiBook {
  title: string;
  author: string;
  /** De HTML van het boek; afbeeldingen staan erin als src="rec:<n>" */
  html: string;
  images: Map<string, Uint8Array>;
  cover: string | null;
}

const NONE = 0xffffffff;
const RECORD = 4096;
const MAX_TEXT = 100 * 1024 * 1024;

const bad = () => new Error(say("geen leesbaar Kindle-boek", "not a readable Kindle book"));

export class DrmError extends Error {}

const ascii = (d: Uint8Array, at: number, n: number) => String.fromCharCode(...d.subarray(at, at + n));
const view = (d: Uint8Array) => new DataView(d.buffer, d.byteOffset, d.byteLength);

function concat(parts: readonly Uint8Array[]): Uint8Array {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) {
    out.set(p, at);
    at += p.length;
  }
  return out;
}

// --- lezen ---

function records(d: Uint8Array): Uint8Array[] {
  if (d.length < 86 || ascii(d, 60, 8) !== "BOOKMOBI") throw bad();
  const v = view(d);
  const n = v.getUint16(76);
  if (!n || 78 + n * 8 > d.length) throw bad();
  const at = Array.from({ length: n }, (_, i) => v.getUint32(78 + i * 8));
  return at.map((from, i) => {
    const to = at[i + 1] ?? d.length;
    if (from > to || to > d.length) throw bad();
    return d.subarray(from, to);
  });
}

/** PalmDoc (LZ77 met een venster van 2047 bytes). */
export function unpackPalm(d: Uint8Array): Uint8Array {
  const out: number[] = [];
  let i = 0;
  while (i < d.length) {
    const c = d[i++];
    if (c >= 1 && c <= 8) {
      for (let k = 0; k < c && i < d.length; k++) out.push(d[i++]);
    } else if (c < 0x80) {
      out.push(c);
    } else if (c >= 0xc0) {
      out.push(0x20, c ^ 0x80);
    } else {
      if (i >= d.length) break;
      const pair = ((c << 8) | d[i++]) & 0x3fff;
      const dist = pair >> 3;
      if (!dist || dist > out.length) throw bad();
      for (let k = (pair & 7) + 3; k > 0; k--) out.push(out[out.length - dist]);
    }
  }
  return Uint8Array.from(out);
}

/** HUFF/CDIC: Huffman-codes die naar een woordenboek van (weer gecomprimeerde) stukken wijzen. */
function huffReader(huff: Uint8Array, cdics: readonly Uint8Array[]): (d: Uint8Array) => Uint8Array {
  if (ascii(huff, 0, 4) !== "HUFF") throw bad();
  const h = view(huff);
  const quick = h.getUint32(8);
  const slow = h.getUint32(12);
  // Een code van n bits, links uitgelijnd in 32 bits
  const high = (max: number, bits: number) => (max + 1) * 2 ** (32 - bits) - 1;
  const first = Array.from({ length: 256 }, (_, i) => {
    const w = h.getUint32(quick + i * 4);
    const bits = w & 0x1f;
    return { bits, done: (w & 0x80) !== 0, max: high(w >>> 8, bits) };
  });
  const min: number[] = [0];
  const max: number[] = [0];
  for (let bits = 1; bits <= 32; bits++) {
    min.push(h.getUint32(slow + (bits - 1) * 8) * 2 ** (32 - bits));
    max.push(high(h.getUint32(slow + (bits - 1) * 8 + 4), bits));
  }
  const dict: { data: Uint8Array; plain: boolean; busy?: boolean }[] = [];
  for (const c of cdics) {
    if (ascii(c, 0, 4) !== "CDIC") throw bad();
    const v = view(c);
    const n = Math.min(2 ** v.getUint32(12), v.getUint32(8) - dict.length);
    for (let i = 0; i < n; i++) {
      const at = 16 + v.getUint16(16 + i * 2);
      const len = v.getUint16(at);
      dict.push({ data: c.subarray(at + 2, at + 2 + (len & 0x7fff)), plain: (len & 0x8000) !== 0 });
    }
  }
  const unpack = (d: Uint8Array): Uint8Array => {
    const out: Uint8Array[] = [];
    const total = d.length * 8;
    let size = 0;
    let pos = 0;
    while (pos < total) {
      const at = pos >> 3;
      const shift = pos & 7;
      // 32 bits vanaf pos; voorbij het eind nullen
      let code = 0;
      for (let k = 0; k < 4; k++) code = code * 256 + (d[at + k] ?? 0);
      if (shift) code = ((code * 2 ** shift) % 2 ** 32) + ((d[at + 4] ?? 0) >> (8 - shift));
      const f = first[Math.floor(code / 2 ** 24)];
      let { bits, max: top } = f;
      if (!bits) throw bad();
      if (!f.done) {
        while (bits <= 32 && code < min[bits]) bits++;
        if (bits > 32) throw bad();
        top = max[bits];
      }
      pos += bits;
      if (pos > total) break;
      const word = dict[Math.floor((top - code) / 2 ** (32 - bits))];
      if (!word || word.busy) throw bad();
      if (!word.plain) {
        word.busy = true;
        word.data = unpack(word.data);
        word.plain = true;
        word.busy = false;
      }
      out.push(word.data);
      size += word.data.length;
      if (size > MAX_TEXT) throw bad();
    }
    return concat(out);
  };
  return unpack;
}

/** Wat er na de tekst in een record staat (index, half teken) gaat eraf. */
export function trimRecord(d: Uint8Array, flags: number): Uint8Array {
  let end = d.length;
  for (let f = flags >> 1; f; f >>= 1) {
    if (!(f & 1)) continue;
    // Een getal van achter naar voren: 7 bits per byte, de eerste heeft bit 7
    let size = 0;
    for (let k = 0; k < 4 && end - 1 - k >= 0; k++) {
      const b = d[end - 1 - k];
      size |= (b & 0x7f) << (7 * k);
      if (b & 0x80) break;
    }
    end -= size;
  }
  if (flags & 1 && end > 0) end -= (d[end - 1] & 3) + 1;
  return d.subarray(0, Math.max(0, end));
}

export function readMobi(bytes: Uint8Array): MobiBook {
  const recs = records(bytes);
  const r0 = recs[0];
  const v = view(r0);
  if (r0.length < 132 || ascii(r0, 16, 4) !== "MOBI") throw bad();
  const u32 = (at: number) => (at + 4 <= r0.length ? v.getUint32(at) : NONE);
  if (v.getUint16(12)) throw new DrmError();
  const compression = v.getUint16(0);
  const count = v.getUint16(8);
  const length = u32(20);
  const version = u32(36);
  const dec = new TextDecoder(u32(28) === 65001 ? "utf-8" : "windows-1252");
  const flags = length >= 0xe4 && version >= 5 && r0.length >= 244 ? v.getUint16(242) : 0;

  let unpack: (d: Uint8Array) => Uint8Array;
  if (compression === 1) unpack = (d) => d;
  else if (compression === 2) unpack = unpackPalm;
  else if (compression === 17480) {
    const at = u32(112);
    if (!recs[at]) throw bad();
    unpack = huffReader(recs[at], recs.slice(at + 1, at + u32(116)));
  } else throw bad();

  const parts: Uint8Array[] = [];
  let size = 0;
  for (const r of recs.slice(1, count + 1)) {
    const p = unpack(trimRecord(r, flags));
    size += p.length;
    if (size > MAX_TEXT) throw bad();
    parts.push(p);
  }
  let text = concat(parts);
  if (version >= 8) {
    // KF8: na de HTML volgen CSS en SVG; FDST zegt waar de HTML ophoudt
    const fdst = recs[u32(192)];
    if (fdst && fdst.length >= 20 && ascii(fdst, 0, 4) === "FDST") text = text.subarray(0, view(fdst).getUint32(16));
  }

  // Titel en auteur: EXTH, anders de volledige naam in de kop
  const nameAt = u32(84);
  let title = dec.decode(r0.subarray(nameAt, nameAt + u32(88)));
  const authors: string[] = [];
  let coverAt = NONE;
  const exth = 16 + length;
  if (u32(128) & 0x40 && exth + 12 <= r0.length && ascii(r0, exth, 4) === "EXTH") {
    let at = exth + 12;
    for (let n = v.getUint32(exth + 8); n > 0 && at + 8 <= r0.length; n--) {
      const type = v.getUint32(at);
      const len = v.getUint32(at + 4);
      if (len < 8 || at + len > r0.length) break;
      const data = r0.subarray(at + 8, at + len);
      if (type === 100) authors.push(dec.decode(data).trim());
      else if (type === 503) title = dec.decode(data);
      else if (type === 201 && data.length === 4) coverAt = view(data).getUint32(0);
      at += len;
    }
  }

  const firstImage = u32(108);
  const images = new Map<string, Uint8Array>();
  const image = (n: number): string => {
    const key = `rec:${n}`;
    const r = recs[firstImage + n - 1];
    if (r && n > 0) images.set(key, r);
    return key;
  };
  const html = dec
    .decode(text)
    .replace(/\u0000/g, "")
    .replace(/\brecindex\s*=\s*["']?(\d+)["']?/gi, (_, n: string) => `src="${image(Number(n))}"`)
    .replace(/\bkindle:embed:([0-9a-v]+)(\?[^"')\s]*)?/gi, (_, n: string) => image(parseInt(n, 32)));
  const cover = coverAt === NONE ? null : image(coverAt + 1);
  return { title: title.trim(), author: authors.filter(Boolean).join(", "), html, images, cover: cover && images.has(cover) ? cover : null };
}

// --- schrijven ---

/** PalmDoc: per record van hooguit 4096 bytes. */
export function packPalm(d: Uint8Array): Uint8Array {
  const out: number[] = [];
  const last = new Map<number, number[]>();
  const key = (i: number) => (d[i] << 16) | (d[i + 1] << 8) | d[i + 2];
  const note = (i: number) => {
    if (i + 2 >= d.length) return;
    const k = key(i);
    const seen = last.get(k);
    if (seen) seen.push(i);
    else last.set(k, [i]);
  };
  let i = 0;
  while (i < d.length) {
    let len = 0;
    let dist = 0;
    if (i + 2 < d.length) {
      const seen = last.get(key(i)) ?? [];
      for (let s = seen.length - 1; s >= 0 && s >= seen.length - 24 && i - seen[s] <= 2047; s--) {
        let n = 3;
        while (n < 10 && i + n < d.length && d[seen[s] + n] === d[i + n]) n++;
        if (n > len) {
          len = n;
          dist = i - seen[s];
        }
        if (n === 10) break;
      }
    }
    if (len) {
      const pair = 0x8000 | (dist << 3) | (len - 3);
      out.push(pair >> 8, pair & 0xff);
      for (let k = 0; k < len; k++) note(i + k);
      i += len;
      continue;
    }
    const c = d[i];
    const next = d[i + 1];
    if (c === 0x20 && next >= 0x40 && next < 0x80) {
      out.push(next ^ 0x80);
      note(i);
      note(i + 1);
      i += 2;
    } else if (c === 0 || (c >= 9 && c < 0x80)) {
      out.push(c);
      note(i++);
    } else {
      // Bytes die zelf een code zouden zijn: tot 8 tegelijk, met het aantal ervoor
      let n = 1;
      while (n < 8 && i + n < d.length && (d[i + n] >= 0x80 || (d[i + n] >= 1 && d[i + n] <= 8))) n++;
      out.push(n);
      for (let k = 0; k < n; k++) {
        out.push(d[i]);
        note(i++);
      }
    }
  }
  return Uint8Array.from(out);
}

const be = (n: number, size = 4) => Uint8Array.from({ length: size }, (_, i) => Math.floor(n / 256 ** (size - 1 - i)) % 256);

export interface MobiChapter {
  title: string;
  html: string;
}

/** De tekst met een inhoudsopgave achteraan: links wijzen in MOBI naar een plek in bytes. */
function mobiText(chapters: readonly MobiChapter[], contents: string, escape: (s: string) => string): Uint8Array {
  const enc = new TextEncoder();
  const pos = (n: number) => String(n).padStart(10, "0");
  const head = (toc: number) => enc.encode(`<html><head><guide><reference type="toc" title="${escape(contents)}" filepos=${pos(toc)} /></guide></head><body>`);
  const parts: Uint8Array[] = [head(0)];
  let size = parts[0].length;
  const add = (s: string) => {
    const b = enc.encode(s);
    parts.push(b);
    size += b.length;
  };
  const starts = chapters.map((c, i) => {
    if (i) add("<mbp:pagebreak/>");
    const at = size;
    add(c.html);
    return at;
  });
  add("<mbp:pagebreak/>");
  parts[0] = head(size);
  add(`<h2>${escape(contents)}</h2>`);
  chapters.forEach((c, i) => add(`<p><a filepos=${pos(starts[i])}>${escape(c.title || String(i + 1))}</a></p>`));
  add("</body></html>");
  return concat(parts);
}

export function writeMobi(book: { title: string; author: string; lang: string; chapters: readonly MobiChapter[]; images: readonly Uint8Array[]; cover?: number; escape: (s: string) => string }): Uint8Array {
  const enc = new TextEncoder();
  const text = mobiText(book.chapters, book.lang === "nl" ? "Inhoud" : "Contents", book.escape);
  const recs: Uint8Array[] = [];
  for (let at = 0; at < text.length; at += RECORD) {
    // Valt een teken over de grens, dan staat de rest ook achter dit record (vlag 1)
    let over = at + RECORD;
    while (over < text.length && (text[over] & 0xc0) === 0x80) over++;
    const rest = text.subarray(at + RECORD, over);
    recs.push(concat([packPalm(text.subarray(at, at + RECORD)), rest, be(rest.length, 1)]));
  }
  const count = recs.length;
  const firstImage = count + 1;
  recs.push(...book.images);
  const flis = recs.length + 1;
  recs.push(concat([enc.encode("FLIS"), be(8), be(0x00410000), be(0), be(NONE), be(0x00010003), be(3), be(1), be(NONE)]));
  recs.push(concat([enc.encode("FCIS"), be(20), be(16), be(1), be(0), be(text.length), be(0), be(32), be(8), be(0x00010001), be(0)]));
  recs.push(Uint8Array.of(0xe9, 0x8e, 0x0d, 0x0a));

  const title = enc.encode(book.title);
  const meta: [number, Uint8Array][] = [];
  if (book.author) meta.push([100, enc.encode(book.author)]);
  meta.push([501, enc.encode("EBOK")], [503, title], [524, enc.encode(book.lang)]);
  if (book.cover !== undefined) meta.push([201, be(book.cover)], [202, be(book.cover)], [203, be(0)]);
  const items = concat(meta.map(([type, data]) => concat([be(type), be(data.length + 8), data])));
  const exth = concat([enc.encode("EXTH"), be(12 + items.length), be(meta.length), items, new Uint8Array((4 - (items.length % 4)) % 4)]);

  const head = new Uint8Array(248);
  const h = new DataView(head.buffer);
  const id = crypto.getRandomValues(new Uint32Array(1))[0];
  h.setUint16(0, 2);
  h.setUint32(4, text.length);
  h.setUint16(8, count);
  h.setUint16(10, RECORD);
  head.set(enc.encode("MOBI"), 16);
  const fields: [number, number][] = [[20, 232], [24, 2], [28, 65001], [32, id], [36, 6], [80, firstImage], [84, head.length + exth.length], [88, title.length], [92, book.lang === "nl" ? 0x13 : 9], [104, 6], [108, book.images.length ? firstImage : NONE], [128, 0x50], [164, NONE], [168, NONE], [196, 1], [200, flis + 1], [204, 1], [208, flis], [212, 1], [224, NONE], [232, NONE], [236, NONE], [240, 1], [244, NONE]];
  for (let at = 40; at < 80; at += 4) h.setUint32(at, NONE);
  for (const [at, n] of fields) h.setUint32(at, n);
  h.setUint16(192, 1);
  h.setUint16(194, count + book.images.length);
  recs.unshift(concat([head, exth, title, new Uint8Array(2048 + ((4 - (title.length % 4)) % 4))]));
  if (recs.length > 0xffff) throw new Error(say("het boek is te groot voor MOBI", "the book is too large for MOBI"));

  // De Palm-database eromheen
  const db = new Uint8Array(78 + recs.length * 8 + 2);
  const p = new DataView(db.buffer);
  db.set(enc.encode(book.title.normalize("NFKD").replace(/[^A-Za-z0-9 ._-]/g, "").slice(0, 31).trim().replace(/ /g, "_") || "book"), 0);
  const now = Math.floor(Date.now() / 1000);
  p.setUint32(36, now);
  p.setUint32(40, now);
  db.set(enc.encode("BOOKMOBI"), 60);
  p.setUint32(68, recs.length * 2 - 1);
  p.setUint16(76, recs.length);
  let at = db.length;
  recs.forEach((r, i) => {
    p.setUint32(78 + i * 8, at);
    p.setUint32(82 + i * 8, i * 2);
    at += r.length;
  });
  return concat([db, ...recs]);
}
