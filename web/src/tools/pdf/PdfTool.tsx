// De PDF-tools (Stirling-achtig). Eén component voor alle bewerkingen: de bronnen (van je
// computer, of uit Bestanden via ?ids=), de opties van de bewerking, en dan downloaden of
// opslaan naast het origineel. Het werk doet de server (app/routers/pdf_tools.py), in een eigen
// proces.

import { type JSX, useEffect, useState } from "react";
import { api, errorFromBody, type FileNode } from "../../api";
import { errorText, fmt, type MessageKey, t } from "../../i18n";
import { Link, nodeHref } from "../../links";
import { pluginOn } from "../../plugins";
import { navigate, useLocation } from "../../router";
import { Button, IconButton } from "../../ui/Button";
import { Icon } from "../../ui/Icon";
import { toast } from "../../ui/toast";
import { appendPage, nextTurn, orderToSpec, PageThumbs } from "./PageThumbs";
import { ColorInput, FormFill, type FormValues, PageDetails, type PageDetail, TextItems, type TextItem } from "./PdfExtras";
import { type RedactBox, RedactBoxes } from "./RedactBoxes";
import { SignaturePad } from "./SignaturePad";
import { AddStep } from "./PdfSequence";
import { whenFree } from "../busy";
import { Check, downloadBlob, FileButton, FilePicker, NumberInput, Pick, Row, TextBox } from "../parts";

export type PdfOp =
  | "merge"
  | "insert"
  | "pages"
  | "remove"
  | "split"
  | "rotate"
  | "compress"
  | "images"
  | "to_images"
  | "numbers"
  | "watermark"
  | "unlock"
  | "text"
  | "crop"
  | "nup"
  | "scale"
  | "blank"
  | "add_blank"
  | "ocr"
  | "extract_images"
  | "add_image"
  | "sign"
  | "flatten"
  | "redact"
  | "strip_meta"
  | "protect"
  | "metadata"
  | "repair"
  | "sanitize"
  | "remove_annots"
  | "overlay"
  | "single_page"
  | "attach"
  | "attachments"
  | "bookmarks"
  | "export"
  | "recolor"
  | "scan"
  | "remove_images"
  | "javascript"
  | "inspect"
  | "auto_rotate"
  | "deskew"
  | "sections"
  | "rename"
  | "unlock_forms"
  | "remove_signatures"
  | "remove_attachments"
  | "form_fill"
  | "add_qr"
  | "add_text";

/** What can be a step of a sequence (PdfSequence.tsx): one PDF in, and no password to store. */
const NO_STEP: ReadonlySet<PdfOp> = new Set(["merge", "images", "insert", "overlay", "attach", "add_image", "sign", "protect", "unlock", "inspect", "form_fill"]);

/** De volgorde van de knoppen bovenaan; het id van de tool is pdf-<op>. */
export const PDF_OPS: readonly PdfOp[] = [
  "merge",
  "insert",
  "split",
  "pages",
  "remove",
  "rotate",
  "auto_rotate",
  "deskew",
  "compress",
  "images",
  "to_images",
  "numbers",
  "watermark",
  "unlock",
  "text",
  "ocr",
  "crop",
  "sections",
  "nup",
  "scale",
  "blank",
  "add_blank",
  "extract_images",
  "add_image",
  "add_qr",
  "add_text",
  "sign",
  "form_fill",
  "unlock_forms",
  "flatten",
  "redact",
  "strip_meta",
  "protect",
  "remove_signatures",
  "metadata",
  "rename",
  "repair",
  "sanitize",
  "remove_annots",
  "overlay",
  "single_page",
  "export",
  "recolor",
  "scan",
  "remove_images",
  "javascript",
  "bookmarks",
  "attach",
  "attachments",
  "remove_attachments",
  "inspect",
];

/** Metadata wijzigen: de velden (docinfo) in de volgorde van het scherm. */
export const META_FIELDS = ["title", "author", "subject", "keywords", "creator", "producer"] as const;
type MetaField = (typeof META_FIELDS)[number];
const META_KEY: Record<MetaField, string> = { title: "Title", author: "Author", subject: "Subject", keywords: "Keywords", creator: "Creator", producer: "Producer" };

/** Meer dan één bron (in volgorde), en afbeeldingen als bron. */
const MULTI: ReadonlySet<PdfOp> = new Set(["merge", "images", "insert", "overlay", "attach"]);
const ACCEPT_PDF = ".pdf,application/pdf";
const ACCEPT_IMG = "image/*,.heic,.heif";
/** Comic books: an archive with a page per image */
const ACCEPT_COMIC = ".cbz,.cbr,.cb7,.cbt";

/** The paper sizes the server knows (PAPER in app/pdftools/work.py), biggest first. */
export const PAPERS = ["a0", "a1", "a2", "a3", "a4", "a5", "a6", "letter", "legal"] as const;
type Paper = (typeof PAPERS)[number];
const paperName = (p: Paper): string => (p.length === 2 ? p.toUpperCase() : p[0].toUpperCase() + p.slice(1));
const isPaper = (v: string): v is Paper => (PAPERS as readonly string[]).includes(v);

/** Where a stamp, an image or a QR code can go. */
const SPOTS = ["bottom-center", "bottom-right", "bottom-left", "top-center", "top-right", "top-left", "center", "middle-left", "middle-right"] as const;

/** Ready-made page orders (page_order in app/pdftools/work.py). */
export const PAGE_ORDERS = ["custom", "reverse", "duplex", "interleave", "odd_even", "remove_first", "remove_last", "remove_first_last", "duplicate"] as const;

/** Wat /tools/pdf/inspect teruggeeft (app/pdftools/work.inspect). */
interface Report {
  pages: number;
  version: number | null;
  metadata: Record<string, string>;
  page_sizes: { size: string; count: number }[];
  fonts: { name: string; embedded: boolean }[];
  fonts_partial: boolean;
  encrypted: boolean;
  permissions: Record<string, boolean> | null;
  form: string | null;
  signatures: number;
  attachments: number;
  tagged: boolean;
  toc: { title: string; level: number; page: number | null }[];
  page_details?: PageDetail[];
  page_details_partial?: boolean;
}

interface Source {
  key: string;
  name: string;
  size: number;
  file?: File;
  id?: string;
  /** Last changed (ms), to sort by date; unknown for some files from Files */
  changed?: number;
}

/** Metadata: fields of your own, one per line as "name = text" (an empty text removes it). */
export function customFields(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of text.split("\n")) {
    const at = line.indexOf("=");
    const name = (at < 0 ? line : line.slice(0, at)).trim();
    if (name) out[name.slice(0, 100)] = at < 0 ? "" : line.slice(at + 1).trim();
  }
  return out;
}

/** One name per line, without the empty ones. */
const lines = (text: string): string[] =>
  text
    .split("\n")
    .map((x) => x.trim())
    .filter(Boolean);

/** How a stamp looks: the options numbers and watermark share. */
function stampLook(o: Opts): Record<string, unknown> {
  return { margin: o.margin, color: o.color, font: o.font, ...(o.bold ? { bold: true } : {}), ...(o.spec.trim() ? { spec: o.spec } : {}) };
}

/** Weglakken: één zoekterm per regel (hooguit 20). */
export const terms = (text: string): string[] =>
  text
    .split("\n")
    .map((x) => x.trim())
    .filter(Boolean)
    .slice(0, 20);

/** Een bladwijzer zoals de server hem krijgt (level vanaf 1, page vanaf 1). */
export interface TocItem {
  title: string;
  level: number;
  page: number;
}

/** Bladwijzers als tekst: per regel "Titel | pagina", twee spaties inspringen per niveau. */
export function tocToText(toc: readonly { title: string; level: number; page: number | null }[]): string {
  return toc
    .filter((x) => x.page !== null)
    .map((x) => `${"  ".repeat(Math.max(0, x.level))}${x.title.replace(/\|/g, "/")} | ${x.page}`)
    .join("\n");
}

/** Terug naar een lijst; null als een regel niet klopt (geen paginanummer, of een niveau overgeslagen). */
export function parseToc(text: string): TocItem[] | null {
  const out: TocItem[] = [];
  let previous = 0;
  for (const raw of text.split("\n")) {
    if (!raw.trim()) continue;
    const m = /^([ \t]*)(.+?)\s*\|\s*(\d+)\s*$/.exec(raw);
    if (!m || !m[2].trim()) return null;
    const indent = m[1].replace(/\t/g, "  ").length;
    const level = Math.floor(indent / 2) + 1;
    if (level > previous + 1 || level > 6) return null;
    out.push({ title: m[2].trim(), level, page: Number(m[3]) });
    previous = level;
  }
  return out;
}

/** Wat de server als bewerking krijgt, met de opties. numbers en watermark zijn allebei stamp. */
export function request(op: PdfOp, o: Opts): { op: string; opts: Record<string, unknown> } {
  switch (op) {
    case "numbers":
      return { op: "stamp", opts: { kind: "numbers", text: o.text || "{n}", position: o.position, size: o.size, start: o.start, ...(o.digits > 1 ? { digits: o.digits } : {}), ...stampLook(o) } };
    case "watermark":
      return {
        op: "stamp",
        opts: {
          kind: "text",
          text: o.text,
          position: o.position,
          size: o.size,
          opacity: o.opacity / 100,
          ...(o.tile ? { tile: true } : {}),
          ...(o.slant === "flat" ? { rotation: 0 } : o.slant === "own" ? { rotation: o.rotation } : {}),
          ...stampLook(o),
        },
      };
    case "split":
      if (o.mode === "size") return { op: "split_size", opts: { max_mb: o.maxMb } };
      if (o.mode === "blank") return { op, opts: { mode: o.mode, level: o.level, ...(o.ignoreText ? { ignore_text: true } : {}) } };
      if (o.mode === "parts") return { op, opts: { mode: o.mode, n: o.parts } };
      return { op, opts: { mode: o.mode, spec: o.spec, n: o.n, level: o.bmLevel } };
    case "protect":
      return { op, opts: { user_password: o.userPw, owner_password: o.ownerPw, ...o.perms } };
    case "metadata":
      return {
        op,
        opts: {
          ...o.meta,
          ...(o.created.trim() ? { created: o.created.trim() } : {}),
          ...(o.modified.trim() ? { modified: o.modified.trim() } : {}),
          ...(o.customText.trim() ? { custom: customFields(o.customText) } : {}),
        },
      };
    case "sanitize":
      return { op, opts: { js: o.js, files: o.files, links: o.links, xmp: o.xmp, ...(o.fonts ? { fonts: true } : {}) } };
    case "remove_annots":
      return { op, opts: { forms: o.forms } };
    case "overlay":
      return { op, opts: { mode: o.overlayMode, repeat: o.repeat, ...(o.overlayOrder === "interleave" ? { order: "interleave" } : {}) } };
    case "bookmarks":
      return { op, opts: { toc: parseToc(o.tocText) ?? [] } };
    case "export":
      return { op, opts: { format: o.exportFormat } };
    case "recolor":
      if (o.recolor === "adjust")
        return { op, opts: { mode: o.recolor, dpi: o.dpi, brightness: o.brightness, contrast: o.contrast, saturation: o.saturation, red: o.red, green: o.green, blue: o.blue } };
      if (o.recolor === "custom") return { op, opts: { mode: o.recolor, dpi: o.dpi, ink: o.ink, paper: o.paperColor } };
      return { op, opts: { mode: o.recolor, dpi: o.dpi, threshold: o.threshold } };
    case "scan":
      return { op, opts: { color: o.scanColor, strength: o.scanStrength, dpi: o.dpi } };
    case "remove_images":
    case "javascript":
      return { op, opts: {} };
    case "attach":
      return { op, opts: o.portfolio ? { portfolio: true } : {} };
    case "remove_attachments":
      return { op, opts: lines(o.removeNames).length ? { remove: lines(o.removeNames) } : {} };
    case "repair":
    case "single_page":
    case "attachments":
    case "rename":
    case "unlock_forms":
    case "remove_signatures":
      return { op, opts: {} };
    case "auto_rotate":
      return { op, opts: o.scans ? {} : { scans: false } };
    case "sections":
      return { op, opts: { cols: o.cols, rows: o.rows, spec: o.spec } };
    case "form_fill":
      return { op, opts: { values: o.values, ...(o.flattenForm ? { flatten: true } : {}) } };
    case "add_qr":
      return { op, opts: { qr: o.qr.trim(), position: o.position, width: o.width, margin: o.margin, opacity: o.opacity / 100, spec: o.spec, ...(o.rotation ? { rotation: o.rotation } : {}) } };
    case "add_text":
      return {
        op,
        opts: { items: o.items.filter((x) => x.text.trim()), size: o.size, color: o.color, font: o.font, ...(o.bold ? { bold: true } : {}) },
      };
    case "merge":
      return o.interleave ? { op, opts: { interleave: true, reverse: o.reverseBacks } } : { op, opts: { spec: o.spec, ...(o.toc ? { toc: true } : {}) } };
    case "rotate":
      return Object.keys(o.turns).length ? { op, opts: { pages: o.turns } } : { op, opts: { angle: o.angle, spec: o.spec } };
    case "compress":
      return {
        op,
        opts: {
          mode: o.compressMode,
          ...(o.target ? { target_kb: o.targetSize * (o.targetUnit === "mb" ? 1024 : 1) } : { dpi: o.dpi, quality: o.quality }),
          ...(o.gray ? { gray: true } : {}),
        },
      };
    case "images":
      return { op, opts: { size: o.paper, margin: o.margin, landscape: o.landscape } };
    case "to_images":
      return {
        op,
        opts: {
          format: o.imgOut === "tiff" ? "tiff" : o.format,
          dpi: o.dpi,
          spec: o.spec,
          ...(o.imgColor !== "color" ? { color: o.imgColor } : {}),
          ...(o.imgOut === "tiff" ? { one: true } : o.imgOut === "cbz" ? { archive: "cbz" } : {}),
        },
      };
    case "crop":
      if (o.cropMode === "auto") return { op, opts: { auto: true, margin: o.keepMargin, spec: o.spec } };
      if (o.cropMode === "box" && o.cropBox.length) {
        const { x, y, w, h } = o.cropBox[0];
        return { op, opts: { box: { x, y, w, h }, spec: o.spec } };
      }
      return { op, opts: { top: o.top, right: o.right, bottom: o.bottom, left: o.left, spec: o.spec } };
    case "nup":
      if (o.grid) return { op, opts: { cols: o.cols, rows: o.rows, size: isPaper(o.paper) ? o.paper : "a4", ...(o.border ? { border: true } : {}) } };
      return {
        op,
        opts: { n: o.perSheet, size: isPaper(o.paper) ? o.paper : "a4", ...(o.perSheet === 2 && o.booklet ? { booklet: true } : {}), ...(o.border ? { border: true } : {}) },
      };
    case "scale":
      if (o.paper === "keep") return { op, opts: { size: "keep", zoom: o.zoom } };
      if (o.paper === "custom") return { op, opts: { size: "custom", width: o.customW, height: o.customH, ...(o.zoom !== 100 ? { zoom: o.zoom } : {}) } };
      return {
        op,
        opts: { size: isPaper(o.paper) ? o.paper : "a4", landscape: o.orient === "auto" ? undefined : o.orient === "landscape", ...(o.zoom !== 100 ? { zoom: o.zoom } : {}) },
      };
    case "blank":
      return { op, opts: { level: o.level, ...(o.ignoreText ? { ignore_text: true } : {}), ...(o.removed ? { removed: true } : {}) } };
    case "add_blank":
      return o.toMultiple ? { op, opts: { to_multiple: o.toMultiple } } : { op, opts: { spec: o.spec, count: o.count } };
    case "ocr":
      return { op, opts: { spec: o.spec } };
    case "extract_images":
      return { op, opts: { spec: o.spec } };
    case "insert":
      return { op, opts: { after: o.after, spec: o.spec } };
    case "redact":
      return {
        op,
        opts: {
          find: terms(o.text),
          match_case: o.matchCase,
          boxes: o.boxes,
          ...(o.regex ? { regex: true } : o.wholeWords ? { whole_words: true } : {}),
          ...(o.redactPages.trim() ? { pages: o.redactPages.trim() } : {}),
          ...(o.color !== "#000000" ? { color: o.color } : {}),
        },
      };
    case "sign":
      return { op: "add_image", opts: { position: o.position, width: o.width, margin: o.margin, opacity: 1, spec: o.spec } };
    case "add_image":
      return { op, opts: { position: o.position, width: o.width, margin: o.margin, opacity: o.opacity / 100, spec: o.spec, ...(o.rotation ? { rotation: o.rotation } : {}) } };
    case "pages":
      if (o.pageOrder !== "custom") return { op, opts: { order: o.pageOrder, ...(o.pageOrder === "duplicate" ? { copies: o.copies } : {}) } };
      return { op, opts: { spec: o.spec } };
    default:
      return { op, opts: { spec: o.spec } };
  }
}

interface Opts {
  spec: string;
  mode: "each" | "ranges" | "every" | "parts" | "blank" | "bookmarks" | "size";
  /** Split in a fixed number of files */
  parts: number;
  /** Splitsen op grootte: hooguit zoveel MB per deel */
  maxMb: number;
  /** Wachtwoord erop: om te openen, en van de eigenaar (rechten) */
  userPw: string;
  ownerPw: string;
  perms: { print: boolean; copy: boolean; modify: boolean; annotate: boolean; forms: boolean };
  /** Metadata wijzigen: de velden ("" = weghalen) */
  meta: Record<MetaField, string>;
  /** Opschonen */
  js: boolean;
  files: boolean;
  links: boolean;
  xmp: boolean;
  /** Opmerkingen weg: ook de formuliervelden */
  forms: boolean;
  overlayMode: "over" | "under";
  /** Bladwijzers bewerken: de lijst als tekst (tocToText) */
  tocText: string;
  /** PDF naar ...: het formaat */
  exportFormat: "docx" | "xlsx" | "csv" | "html" | "md" | "rtf" | "odt" | "epub";
  /** Kleuren aanpassen */
  recolor: "invert" | "gray" | "bw" | "sepia" | "contrast" | "adjust" | "custom";
  /** Adjust: percent, 100 = as it is */
  brightness: number;
  contrast: number;
  saturation: number;
  red: number;
  green: number;
  blue: number;
  /** Two colours of your own: what is dark and what is light */
  ink: string;
  paperColor: string;
  threshold: number;
  /** Scan-effect */
  scanColor: boolean;
  scanStrength: "licht" | "normaal" | "sterk";
  repeat: "cycle" | "first" | "once";
  n: number;
  /** Splitsen per bladwijzer: het niveau (1 = bovenste) */
  bmLevel: number;
  angle: 90 | 180 | 270;
  dpi: number;
  quality: number;
  paper: Paper | "fit" | "custom" | "keep";
  /** Scale: a size of your own (mm), and the content smaller or bigger (percent) */
  customW: number;
  customH: number;
  zoom: number;
  margin: number;
  landscape: boolean;
  format: "png" | "jpg" | "webp" | "tiff" | "gif" | "bmp";
  imgColor: "color" | "gray" | "bw";
  /** An image per page, one TIFF with all pages, or a comic book (CBZ) */
  imgOut: "pages" | "tiff" | "cbz";
  text: string;
  position: string;
  size: number;
  opacity: number;
  start: number;
  password: string;
  top: number;
  right: number;
  bottom: number;
  left: number;
  perSheet: 2 | 4 | 6 | 9;
  /** 2 per vel in de volgorde van een geniet boekje */
  booklet: boolean;
  orient: "auto" | "portrait" | "landscape";
  level: number;
  width: number;
  after: number;
  matchCase: boolean;
  /** Weglakken: getekende vakken */
  boxes: RedactBox[];
  /** Draaien per pagina (paginanummer -> hoek) */
  turns: Record<number, number>;
  /** Pagina's herschikken door te slepen: de nieuwe volgorde (null = met de hand) */
  order: number[] | null;
  /** Samenvoegen: dubbelzijdig gescand, om en om (achterkanten eventueel omgekeerd) */
  interleave: boolean;
  reverseBacks: boolean;
  /** PDF kleiner maken in grijstinten */
  gray: boolean;
  /** Lege pagina's invoegen: zoveel na elke gekozen pagina */
  count: number;
  /** Of: achteraan aanvullen tot een veelvoud van 2 of 4 (0 = niet) */
  toMultiple: 0 | 2 | 4;
  /** Merge: a bookmark per file */
  toc: boolean;
  /** Blank pages: a page with only text counts as blank too; also give what was removed */
  ignoreText: boolean;
  removed: boolean;
  /** Compress: keep the text (images) or every page one image (pages); to a size */
  compressMode: "images" | "pages";
  target: boolean;
  targetSize: number;
  targetUnit: "kb" | "mb";
  /** Stamps and text: how they look */
  digits: number;
  color: string;
  font: "helvetica" | "times" | "courier";
  bold: boolean;
  /** Watermark: along the diagonal, flat, or an angle of your own (`rotation`, also of an image) */
  slant: "auto" | "flat" | "own";
  rotation: number;
  tile: boolean;
  /** Crop: margins, the white around the content, or a box drawn on the preview */
  cropMode: "margins" | "auto" | "box";
  keepMargin: number;
  cropBox: RedactBox[];
  /** Per sheet: a grid of your own, and a line around every page */
  grid: boolean;
  cols: number;
  rows: number;
  border: boolean;
  /** Redact: regular expressions, whole words only, whole pages */
  regex: boolean;
  wholeWords: boolean;
  redactPages: string;
  /** Metadata: dates (empty: as they are) and fields of your own ("name = text" per line) */
  created: string;
  modified: string;
  customText: string;
  /** Sanitize: embedded fonts too */
  fonts: boolean;
  /** Overlay with more layer files: file after file, or a page of each in turn */
  overlayOrder: "sequence" | "interleave";
  /** Attachments: open on the list of files; which ones to remove (a name per line, empty: all) */
  portfolio: boolean;
  removeNames: string;
  /** Pages: a ready-made order, and how often every page (duplicate) */
  pageOrder: (typeof PAGE_ORDERS)[number];
  copies: number;
  /** Auto-rotate: scans too (text recognition looks which way they are up) */
  scans: boolean;
  /** Fill in a form: the changed fields, and make them part of the page afterwards */
  values: FormValues;
  flattenForm: boolean;
  /** QR code: the text or link in it */
  qr: string;
  /** Text on a page */
  items: TextItem[];
}

export function defaults(op: PdfOp): Opts {
  return {
    spec: "",
    mode: "each",
    parts: 2,
    maxMb: 10,
    userPw: "",
    ownerPw: "",
    perms: { print: true, copy: true, modify: true, annotate: true, forms: true },
    meta: { title: "", author: "", subject: "", keywords: "", creator: "", producer: "" },
    js: true,
    files: true,
    links: false,
    xmp: false,
    forms: false,
    overlayMode: "over",
    tocText: "",
    exportFormat: "docx",
    recolor: "invert",
    brightness: 100,
    contrast: 100,
    saturation: 100,
    red: 100,
    green: 100,
    blue: 100,
    ink: "#000000",
    paperColor: "#ffffff",
    threshold: 160,
    scanColor: false,
    scanStrength: "normaal",
    repeat: "cycle",
    n: 2,
    bmLevel: 1,
    angle: 90,
    dpi: op === "compress" ? 120 : 150,
    quality: 70,
    paper: "a4",
    customW: 210,
    customH: 297,
    zoom: 100,
    margin: 10,
    landscape: false,
    gray: false,
    format: "png",
    imgColor: "color",
    imgOut: "pages",
    text: op === "numbers" ? "{n} / {total}" : op === "watermark" ? t("tools.pdf.watermarkDefault") : "",
    position: op === "watermark" ? "center" : op === "add_image" || op === "sign" || op === "add_qr" ? "bottom-right" : "bottom-center",
    size: op === "watermark" ? 60 : 11,
    opacity: op === "add_image" || op === "add_qr" ? 100 : 25,
    start: 1,
    password: "",
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    perSheet: 2,
    booklet: false,
    toMultiple: 0,
    orient: "auto",
    level: 0.5,
    width: op === "sign" ? 50 : op === "add_qr" ? 25 : 40,
    after: 1,
    matchCase: false,
    boxes: [],
    turns: {},
    order: null,
    interleave: false,
    reverseBacks: true,
    count: 1,
    toc: false,
    ignoreText: false,
    removed: false,
    compressMode: "images",
    target: false,
    targetSize: 5,
    targetUnit: "mb",
    digits: 1,
    color: op === "numbers" || op === "watermark" ? "#5a5a5a" : "#000000",
    font: "helvetica",
    bold: false,
    slant: "auto",
    rotation: 0,
    tile: false,
    cropMode: "margins",
    keepMargin: 5,
    cropBox: [],
    grid: false,
    cols: 2,
    rows: op === "sections" ? 1 : 2,
    border: false,
    regex: false,
    wholeWords: false,
    redactPages: "",
    created: "",
    modified: "",
    customText: "",
    fonts: false,
    overlayOrder: "sequence",
    portfolio: false,
    removeNames: "",
    pageOrder: "custom",
    copies: 2,
    scans: true,
    values: {},
    flattenForm: false,
    qr: "",
    items: [],
  };
}

/** The sources by name (2 before 10) or from old to new; the same date keeps the order by name. */
export function sortSources<T extends { name: string; changed?: number }>(list: readonly T[], by: "name" | "date"): T[] {
  const byName = (a: T, b: T) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" });
  return [...list].sort((a, b) => (by === "date" ? (a.changed ?? 0) - (b.changed ?? 0) : 0) || byName(a, b));
}

export function fileName(res: Response, fallback: string): string {
  const cd = res.headers.get("Content-Disposition") ?? "";
  const star = /filename\*=UTF-8''([^;]+)/i.exec(cd);
  if (star) return decodeURIComponent(star[1]);
  const plain = /filename="([^"]+)"/i.exec(cd);
  return plain ? plain[1] : fallback;
}

export async function errorOf(res: Response): Promise<string> {
  try {
    return errorText(errorFromBody(res.status, await res.json()));
  } catch {
    return t("tools.pdf.failed");
  }
}

/** The links to every PDF tool, with the chosen files. */
export function PdfNav({ current, ids }: { current: PdfOp | "sequence"; ids: string }): JSX.Element {
  return (
    <nav className="tools-pdf-ops" aria-label={t("tools.cats.pdf")}>
      {([...PDF_OPS, "sequence"] as const).map((x) => (
        <Link
          key={x}
          to={`/tools/pdf-${x}${ids ? `?ids=${encodeURIComponent(ids)}` : ""}`}
          aria-current={x === current ? "page" : undefined}
          className={x === current ? "current" : undefined}
        >
          {t(`tools.items.pdf-${x}.name` as MessageKey)}
        </Link>
      ))}
    </nav>
  );
}

export function PdfTool({ op }: { op: PdfOp }): JSX.Element {
  const { query } = useLocation();
  const ids = query.get("ids") ?? "";
  const [sources, setSources] = useState<Source[]>([]);
  const [o, setO] = useState<Opts>(() => defaults(op));
  const [busy, setBusy] = useState<"download" | "save" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pages, setPages] = useState<number | null>(null);
  const [saved, setSaved] = useState<FileNode[]>([]);
  // Logo erop: de afbeelding komt altijd van je computer
  const [image, setImage] = useState<File | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const multi = MULTI.has(op);
  const set = (p: Partial<Opts>) => setO({ ...o, ...p });

  // De bestanden uit Bestanden (?ids=a,b): hun naam en grootte ophalen
  useEffect(() => {
    let live = true;
    const list = ids.split(",").filter(Boolean).slice(0, 100);
    Promise.all(list.map((id) => api.request<FileNode>("GET", `/api/v1/files/${encodeURIComponent(id)}`).catch(() => null))).then(
      (nodes) => {
        if (!live) return;
        setSources(
          nodes
            .filter((n): n is FileNode => !!n && n.kind === "file")
            .map((n) => ({ key: `id-${n.id}`, name: n.name, size: n.size ?? 0, id: n.id, changed: Date.parse(n.modified_at) || undefined })),
        );
      },
    );
    return () => {
      live = false;
    };
  }, [ids]);

  const used = multi ? sources : sources.slice(0, 1);
  // Dubbelzijdig samenvoegen kan alleen met precies twee PDF's (voorkanten, dan achterkanten)
  const twoPdfs = op === "merge" && used.length === 2 && used.every((u) => /\.pdf$/i.test(u.name));
  const fromFiles = used.some((s) => s.id);

  // Het aantal pagina's van de eerste PDF (voor de bereiken)
  useEffect(() => {
    setPages(null);
    const first = used[0];
    if (!first || multi || !/\.pdf$/i.test(first.name)) return;
    let live = true;
    const form = new FormData();
    if (first.file) form.append("files", first.file);
    if (first.id) form.append("ids", first.id);
    form.append("opts", JSON.stringify({ password: o.password || undefined }));
    // Bij 429 (nog een zware tool van jou bezig) even wachten en opnieuw
    (async () => {
      const r = await whenFree(() => api.rawRequest("/api/v1/tools/pdf/info", { method: "POST", body: form }), {
        alive: () => live,
      }).catch(() => null);
      const b = r ? ((await r.json()) as { pages?: number }) : null;
      if (live) setPages(b?.pages ?? null);
    })();
    return () => {
      live = false;
    };
  }, [used[0]?.key, multi, o.password]);

  // Metadata wijzigen: de huidige waarden invullen (via inspect)
  useEffect(() => {
    const first = used[0];
    if (op !== "metadata" || !first) return;
    let live = true;
    const form = new FormData();
    if (first.file) form.append("files", first.file);
    if (first.id) form.append("ids", first.id);
    form.append("opts", JSON.stringify({ password: o.password || undefined }));
    (async () => {
      const r = await whenFree(() => api.rawRequest("/api/v1/tools/pdf/inspect", { method: "POST", body: form }), { alive: () => live }).catch(() => null);
      const b = r?.ok ? ((await r.json()) as { metadata?: Record<string, string> }) : null;
      if (!live || !b) return;
      const meta = Object.fromEntries(META_FIELDS.map((k) => [k, b.metadata?.[META_KEY[k]] ?? ""])) as Record<MetaField, string>;
      setO((prev) => ({ ...prev, meta }));
    })();
    return () => {
      live = false;
    };
  }, [op, used[0]?.key, o.password]);

  // Bladwijzers bewerken: de huidige bladwijzers invullen (via inspect)
  useEffect(() => {
    const first = used[0];
    if (op !== "bookmarks" || !first) return;
    let live = true;
    const form = new FormData();
    if (first.file) form.append("files", first.file);
    if (first.id) form.append("ids", first.id);
    form.append("opts", JSON.stringify({ password: o.password || undefined }));
    (async () => {
      const r = await whenFree(() => api.rawRequest("/api/v1/tools/pdf/inspect", { method: "POST", body: form }), { alive: () => live }).catch(() => null);
      const b = r?.ok ? ((await r.json()) as Partial<Report>) : null;
      if (live && b) setO((prev) => ({ ...prev, tocText: tocToText(b.toc ?? []) }));
    })();
    return () => {
      live = false;
    };
  }, [op, used[0]?.key, o.password]);

  // Een handtekening komt standaard op de laatste pagina
  useEffect(() => {
    if (op === "sign" && pages && !o.spec) setO((prev) => ({ ...prev, spec: String(pages) }));
  }, [op, pages]);

  function addFiles(files: File[]): void {
    const extra = files.map((f, i) => ({ key: `f-${Date.now()}-${i}-${f.name}`, name: f.name, size: f.size, file: f, changed: f.lastModified }));
    setSources(multi ? [...sources, ...extra] : extra.slice(0, 1));
    setSaved([]);
    // Vakken horen bij de pagina's van het vorige bestand
    if (!multi) setO((prev) => ({ ...prev, boxes: [], turns: {}, order: null, cropBox: [], values: {}, items: [] }));
  }

  function move(i: number, by: number): void {
    const next = [...sources];
    const [x] = next.splice(i, 1);
    next.splice(i + by, 0, x);
    setSources(next);
  }

  async function run(save: boolean): Promise<void> {
    setBusy(save ? "save" : "download");
    setError(null);
    setSaved([]);
    setReport(null);
    const { op: serverOp, opts } = request(op, { ...o, interleave: o.interleave && twoPdfs });
    if (o.password) opts.password = o.password;
    const form = new FormData();
    // De server zet eerst de uploads en dan de bestanden uit Bestanden op een rij: bij samenvoegen
    // telt de volgorde, dus daar niet gemengd
    const ordered = used;
    const mixed = ordered.some((s) => s.file) && ordered.some((s) => s.id);
    if (mixed && multi) {
      setError(t("tools.pdf.mixed"));
      setBusy(null);
      return;
    }
    for (const s of ordered) if (s.file) form.append("files", s.file);
    if ((op === "add_image" || op === "sign") && image) form.append("files", image);
    form.append("ids", ordered.filter((s) => s.id).map((s) => s.id).join(","));
    form.append("opts", JSON.stringify(opts));
    form.append("save", save ? "true" : "false");
    try {
      // Bij 429 is het meestal ons eigen voorwerk (aantal pagina's, voorbeelden): even wachten
      const res = await whenFree(() => api.rawRequest(`/api/v1/tools/pdf/${serverOp}`, { method: "POST", body: form }));
      if (!res.ok) {
        setError(await errorOf(res));
        return;
      }
      if (serverOp === "inspect") {
        setReport((await res.json()) as Report);
      } else if (save) {
        const body = (await res.json()) as { nodes: FileNode[] };
        setSaved(body.nodes);
        toast(t("tools.pdf.savedToast", { n: body.nodes.length }));
      } else {
        const blob = await res.blob();
        downloadBlob(blob, fileName(res, "resultaat.pdf"));
      }
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  const accept = op === "images" ? `${ACCEPT_IMG},${ACCEPT_COMIC}` : op === "merge" ? `${ACCEPT_PDF},${ACCEPT_IMG}` : op === "attach" ? "" : ACCEPT_PDF;
  // Pages by hand (a range, or dragging) or in a ready-made order
  const ownPages = op === "pages" && o.pageOrder === "custom";
  const texts = o.items.filter((x) => x.text.trim()).length;
  const needsText = op === "watermark" && !o.text.trim();
  const ready =
    used.length > 0 &&
    !(op === "merge" && used.length < 2) &&
    !(op === "insert" && used.length !== 2) &&
    !(op === "overlay" && (used.length < 2 || used.length > 11)) &&
    !(op === "attach" && used.length < 2) &&
    !(op === "bookmarks" && parseToc(o.tocText) === null) &&
    !(op === "protect" && !o.userPw && !o.ownerPw) &&
    !(op === "sanitize" && !(o.js || o.files || o.links || o.xmp || o.fonts)) &&
    !needsText &&
    !(op === "split" && o.mode === "ranges" && !o.spec.trim()) &&
    !((op === "add_image" || op === "sign") && !image) &&
    !(op === "crop" && o.cropMode === "margins" && !(o.top || o.right || o.bottom || o.left)) &&
    !(op === "crop" && o.cropMode === "box" && !o.cropBox.length) &&
    !((op === "sections" || (op === "nup" && o.grid)) && o.cols * o.rows < 2) &&
    !(op === "form_fill" && !Object.keys(o.values).length) &&
    !(op === "add_qr" && !o.qr.trim()) &&
    !(op === "add_text" && !texts) &&
    !(op === "redact" && !terms(o.text).length && !o.boxes.length && !o.redactPages.trim());
  // A step needs its own settings, not a file
  const stepReady =
    !needsText &&
    !(op === "bookmarks" && !parseToc(o.tocText)?.length) &&
    !(op === "sanitize" && !(o.js || o.files || o.links || o.xmp || o.fonts)) &&
    !(op === "split" && o.mode === "ranges" && !o.spec.trim()) &&
    !((ownPages || op === "remove") && !o.spec.trim()) &&
    !(op === "crop" && o.cropMode === "margins" && !(o.top || o.right || o.bottom || o.left)) &&
    !(op === "crop" && o.cropMode === "box" && !o.cropBox.length) &&
    !((op === "sections" || (op === "nup" && o.grid)) && o.cols * o.rows < 2) &&
    !(op === "add_qr" && !o.qr.trim()) &&
    !(op === "add_text" && !texts) &&
    !(op === "redact" && !terms(o.text).length && !o.boxes.length && !o.redactPages.trim());
  // Het aantal pagina's staat al bij het bestand; hier blijft de uitleg van het bereik staan
  const rangeHint = t("tools.pdf.specHint");

  return (
    <>
      <PdfNav current={op} ids={ids} />

      <section className="tools-pdf-sources" aria-labelledby="pdf-sources">
        <h3 id="pdf-sources">{op === "insert" ? t("tools.pdf.insertSources") : op === "overlay" ? t("tools.pdf.overlaySources") : op === "attach" ? t("tools.pdf.attachSources") : multi ? t("tools.pdf.sourcesMany") : t("tools.pdf.sourceOne")}</h3>
        {sources.length ? (
          <ol className="tools-pdf-list">
            {(multi ? sources : sources.slice(0, 1)).map((s, i) => (
              <li key={s.key}>
                <Icon name={s.id ? "file" : "upload"} size={16} />
                <span className="tools-pdf-name">{s.name}</span>
                <span className="muted">
                  {fmt.bytes(s.size)}
                  {s.id ? ` · ${t("tools.pdf.fromFiles")}` : ""}
                </span>
                {multi && (
                  <>
                    <IconButton icon="chevron-up" label={t("tools.shortcuts.up")} disabled={i === 0} onClick={() => move(i, -1)} />
                    <IconButton icon="chevron-down" label={t("tools.shortcuts.down")} disabled={i === sources.length - 1} onClick={() => move(i, 1)} />
                  </>
                )}
                <IconButton icon="close" label={t("tools.shortcuts.remove")} onClick={() => setSources(sources.filter((x) => x.key !== s.key))} />
              </li>
            ))}
          </ol>
        ) : (
          <p className="muted">{t("tools.pdf.noSources")}</p>
        )}
        {(op === "merge" || op === "images") && sources.length > 1 && (
          <Row>
            <Button variant="ghost" onClick={() => setSources(sortSources(sources, "name"))}>
              {t("tools.pdf.sortName")}
            </Button>
            <Button variant="ghost" onClick={() => setSources(sortSources(sources, "date"))}>
              {t("tools.pdf.sortDate")}
            </Button>
            <Button variant="ghost" onClick={() => setSources([...sources].reverse())}>
              {t("tools.pdf.sortReverse")}
            </Button>
          </Row>
        )}
        <Row>
          <FilePicker label={multi ? t("tools.pdf.addFiles") : t("tools.pdf.chooseFile")} accept={accept} multiple={multi} paste onFiles={addFiles} />
          {ids && (
            <Button variant="ghost" icon="close" onClick={() => navigate(`/tools/pdf-${op}`)}>
              {t("tools.pdf.clearFiles")}
            </Button>
          )}
        </Row>
        {pages !== null && <p className="muted">{t("tools.pdf.pagesKnown", { n: pages })}</p>}
      </section>

      <section className="tools-pdf-opts" aria-label={t("tools.pdf.options")}>
        {op === "pages" && (
          <>
            <Row>
              <Pick
                label={t("tools.pdf.pageOrder")}
                value={o.pageOrder}
                options={PAGE_ORDERS.map((x) => [x, t(`tools.pdf.pageOrders.${x}` as MessageKey)] as const)}
                onChange={(v) => set({ pageOrder: v, order: null })}
              />
              {o.pageOrder === "duplicate" && <NumberInput label={t("tools.pdf.copies")} value={o.copies} min={2} max={10} onChange={(v) => set({ copies: v })} />}
            </Row>
            {(o.pageOrder === "duplex" || o.pageOrder === "interleave" || o.pageOrder === "odd_even") && (
              <p className="muted">{t(`tools.pdf.pageOrderHint.${o.pageOrder}` as MessageKey)}</p>
            )}
          </>
        )}
        {(ownPages || op === "remove") && (
          <TextBox
            label={op === "pages" ? t("tools.pdf.specKeep") : t("tools.pdf.specRemove")}
            value={o.spec}
            onChange={(v) => set({ spec: v, order: null })}
            rows={1}
            placeholder={op === "pages" ? "1-3, 5, 8-" : "2, 4-6"}
          />
        )}
        {ownPages && pages !== null && pages > 1 && pages <= 300 && (
          <Row>
            {o.order ? (
              <Button variant="ghost" onClick={() => set({ order: null, spec: "" })}>
                {t("tools.pdf.orderStop")}
              </Button>
            ) : (
              <Button
                icon="move"
                onClick={() => {
                  const all = Array.from({ length: pages }, (_, i) => i + 1);
                  set({ order: all, spec: orderToSpec(all) });
                }}
              >
                {t("tools.pdf.orderStart")}
              </Button>
            )}
          </Row>
        )}
        {op === "rotate" && (
          <PageThumbs
            source={pages !== null && used[0] && /\.pdf$/i.test(used[0].name) ? used[0] : null}
            password={o.password}
            turns={o.turns}
            onPick={(n) => set({ turns: nextTurn(o.turns, n) })}
          />
        )}
        {(ownPages || op === "remove") && (
          <PageThumbs
            source={pages !== null && used[0] && /\.pdf$/i.test(used[0].name) ? used[0] : null}
            password={o.password}
            onPick={(n) => set({ spec: appendPage(o.spec, n) })}
            order={op === "pages" && o.order ? o.order : undefined}
            onOrder={(order) => set({ order, spec: orderToSpec(order) })}
          />
        )}
        {(ownPages ||
          op === "remove" ||
          op === "rotate" ||
          op === "to_images" ||
          op === "crop" ||
          op === "ocr" ||
          op === "extract_images" ||
          op === "add_image" ||
          op === "sign" ||
          op === "deskew" ||
          op === "sections" ||
          op === "add_qr" ||
          op === "numbers" ||
          op === "watermark") && <p className="muted">{rangeHint}</p>}
        {(op === "crop" || op === "ocr" || op === "extract_images" || op === "add_image" || op === "sign" || op === "deskew" || op === "sections" || op === "add_qr") && (
          <TextBox label={t("tools.pdf.specWhich")} value={o.spec} onChange={(v) => set({ spec: v })} rows={1} placeholder={t("tools.pdf.all")} />
        )}
        {op === "crop" && (
          <>
            <Row>
              <Pick
                label={t("tools.pdf.cropMode")}
                value={o.cropMode}
                options={[
                  ["margins", t("tools.pdf.cropMargins")],
                  ["auto", t("tools.pdf.cropAuto")],
                  ["box", t("tools.pdf.cropBoxMode")],
                ]}
                onChange={(v) => set({ cropMode: v })}
              />
              {o.cropMode === "auto" && <NumberInput label={t("tools.pdf.cropKeep")} value={o.keepMargin} min={0} max={100} onChange={(v) => set({ keepMargin: v })} />}
            </Row>
            {o.cropMode === "margins" && (
              <Row>
                {(["top", "right", "bottom", "left"] as const).map((side) => (
                  <NumberInput
                    key={side}
                    label={t(`tools.pdf.side.${side}` as MessageKey)}
                    value={o[side]}
                    min={0}
                    max={500}
                    onChange={(v) => set({ [side]: v } as Partial<Opts>)}
                  />
                ))}
              </Row>
            )}
            {o.cropMode === "box" && (
              <RedactBoxes single source={pages !== null ? (used[0] ?? null) : null} password={o.password} pages={pages} value={o.cropBox} onChange={(cropBox) => set({ cropBox })} />
            )}
            <p className="muted">{o.cropMode === "auto" ? t("tools.pdf.cropAutoNote") : o.cropMode === "box" ? t("tools.pdf.cropBoxNote") : t("tools.pdf.cropNote")}</p>
          </>
        )}
        {op === "sections" && (
          <>
            <Row>
              <NumberInput label={t("tools.pdf.cols")} value={o.cols} min={1} max={8} onChange={(v) => set({ cols: v })} />
              <NumberInput label={t("tools.pdf.rows")} value={o.rows} min={1} max={8} onChange={(v) => set({ rows: v })} />
            </Row>
            <p className="muted">{t("tools.pdf.sectionsHint")}</p>
          </>
        )}
        {op === "deskew" && <p className="muted">{t("tools.pdf.deskewHint")}</p>}
        {op === "auto_rotate" && (
          <>
            <Check label={t("tools.pdf.autoRotateScans")} checked={o.scans} onChange={(v) => set({ scans: v })} />
            <p className="muted">{t("tools.pdf.autoRotateHint")}</p>
          </>
        )}
        {op === "rename" && <p className="muted">{t("tools.pdf.renameHint")}</p>}
        {op === "unlock_forms" && <p className="muted">{t("tools.pdf.unlockFormsHint")}</p>}
        {op === "remove_signatures" && <p className="muted">{t("tools.pdf.removeSignaturesHint")}</p>}
        {op === "remove_attachments" && (
          <>
            <TextBox label={t("tools.pdf.removeNames")} value={o.removeNames} onChange={(v) => set({ removeNames: v })} rows={3} mono={false} placeholder={t("tools.pdf.all")} />
            <p className="muted">{t("tools.pdf.removeAttachmentsHint")}</p>
          </>
        )}
        {op === "form_fill" && (
          <>
            <FormFill source={pages !== null ? (used[0] ?? null) : null} password={o.password} values={o.values} onChange={(values) => set({ values })} />
            <Check label={t("tools.pdf.formFlatten")} checked={o.flattenForm} onChange={(v) => set({ flattenForm: v })} />
            <p className="muted">{t("tools.pdf.formHint")}</p>
          </>
        )}
        {op === "add_text" && (
          <>
            <p className="muted">{t("tools.pdf.textHint")}</p>
            <TextItems source={pages !== null ? (used[0] ?? null) : null} password={o.password} pages={pages} value={o.items} onChange={(items) => set({ items })} />
            <Row>
              <NumberInput label={t("tools.pdf.fontSize")} value={o.size} min={6} max={200} onChange={(v) => set({ size: v })} />
              <Pick
                label={t("tools.pdf.font")}
                value={o.font}
                options={[
                  ["helvetica", "Helvetica"],
                  ["times", "Times"],
                  ["courier", "Courier"],
                ]}
                onChange={(v) => set({ font: v })}
              />
              <Check label={t("tools.pdf.bold")} checked={o.bold} onChange={(v) => set({ bold: v })} />
              <ColorInput label={t("tools.pdf.color")} value={o.color} onChange={(v) => set({ color: v })} />
            </Row>
          </>
        )}
        {op === "nup" && (
          <Row>
            <Check label={t("tools.pdf.gridOwn")} checked={o.grid} onChange={(v) => set({ grid: v })} />
            {o.grid ? (
              <>
                <NumberInput label={t("tools.pdf.cols")} value={o.cols} min={1} max={8} onChange={(v) => set({ cols: v })} />
                <NumberInput label={t("tools.pdf.rows")} value={o.rows} min={1} max={8} onChange={(v) => set({ rows: v })} />
              </>
            ) : (
              <Pick
                label={t("tools.pdf.perSheet")}
                value={o.perSheet}
                options={[
                  [2, t("tools.pdf.perSheet2")],
                  [4, t("tools.pdf.perSheet4")],
                  [6, t("tools.pdf.perSheet6")],
                  [9, t("tools.pdf.perSheet9")],
                ]}
                onChange={(v) => set({ perSheet: v })}
              />
            )}
            {!o.grid && o.perSheet === 2 && <Check label={t("tools.pdf.booklet")} checked={o.booklet} onChange={(v) => set({ booklet: v })} />}
            <Pick
              label={t("tools.pdf.paper")}
              value={isPaper(o.paper) ? o.paper : "a4"}
              options={(["a3", "a4", "a5", "letter", "legal"] as const).map((x) => [x, paperName(x)] as const)}
              onChange={(v) => set({ paper: v })}
            />
            <Check label={t("tools.pdf.border")} checked={o.border} onChange={(v) => set({ border: v })} />
          </Row>
        )}
        {op === "scale" && (
          <>
            <Row>
              <Pick
                label={t("tools.pdf.paper")}
                value={o.paper === "fit" ? "a4" : o.paper}
                options={[...PAPERS.map((x) => [x, paperName(x)] as const), ["custom", t("tools.pdf.paperCustom")] as const, ["keep", t("tools.pdf.paperKeep")] as const]}
                onChange={(v) => set({ paper: v })}
              />
              {o.paper === "custom" && (
                <>
                  <NumberInput label={t("tools.pdf.paperWidth")} value={o.customW} min={20} max={5000} onChange={(v) => set({ customW: v })} />
                  <NumberInput label={t("tools.pdf.paperHeight")} value={o.customH} min={20} max={5000} onChange={(v) => set({ customH: v })} />
                </>
              )}
              {o.paper !== "custom" && o.paper !== "keep" && (
                <Pick
                  label={t("tools.pdf.orient")}
                  value={o.orient}
                  options={[
                    ["auto", t("tools.pdf.orientAuto")],
                    ["portrait", t("tools.pdf.orientPortrait")],
                    ["landscape", t("tools.pdf.landscape")],
                  ]}
                  onChange={(v) => set({ orient: v })}
                />
              )}
              <NumberInput label={t("tools.pdf.zoom")} value={o.zoom} min={10} max={400} onChange={(v) => set({ zoom: v })} />
            </Row>
            <p className="muted">{t("tools.pdf.scaleNote")}</p>
          </>
        )}
        {op === "nup" && !o.grid && o.perSheet === 2 && o.booklet && <p className="muted">{t("tools.pdf.bookletHint")}</p>}
        {op === "add_blank" && (
          <>
            <Row>
              <Pick
                label={t("tools.pdf.toMultiple")}
                value={o.toMultiple}
                options={[
                  [0, t("tools.pdf.toMultiple0")],
                  [2, t("tools.pdf.toMultiple2")],
                  [4, t("tools.pdf.toMultiple4")],
                ]}
                onChange={(v) => set({ toMultiple: v })}
              />
              {!o.toMultiple && (
                <>
                  <TextBox label={t("tools.pdf.blankAfter")} value={o.spec} onChange={(v) => set({ spec: v })} rows={1} placeholder={t("tools.pdf.blankAfterAll")} />
                  <NumberInput label={t("tools.pdf.blankCount")} value={o.count} min={1} max={10} onChange={(v) => set({ count: v })} />
                </>
              )}
            </Row>
            <p className="muted">{t("tools.pdf.blankAddHint")}</p>
          </>
        )}
        {op === "blank" && (
          <>
            <Row>
              <Pick
                label={t("tools.pdf.blankLevel")}
                value={o.level}
                options={[
                  [0.1, t("tools.pdf.blankStrict")],
                  [0.5, t("tools.pdf.blankNormal")],
                  [2, t("tools.pdf.blankLoose")],
                ]}
                onChange={(v) => set({ level: v })}
              />
              <Check label={t("tools.pdf.blankIgnoreText")} checked={o.ignoreText} onChange={(v) => set({ ignoreText: v })} />
              <Check label={t("tools.pdf.blankRemoved")} checked={o.removed} onChange={(v) => set({ removed: v })} />
            </Row>
            <p className="muted">{t("tools.pdf.blankNote")}</p>
          </>
        )}
        {op === "ocr" && <p className="muted">{t("tools.pdf.ocrNote")}</p>}
        {op === "add_image" && (
          <Row>
            <FileButton label={image ? t("tools.pdf.imageOther") : t("tools.pdf.imageChoose")} accept={ACCEPT_IMG} onFile={(f) => setImage(f)} />
            {image && (
              <span className="muted">
                {image.name} · {fmt.bytes(image.size)}
              </span>
            )}
          </Row>
        )}
        {op === "add_qr" && (
          <>
            <TextBox
              label={t("tools.pdf.qrText")}
              value={o.qr}
              onChange={(v) => set({ qr: v.slice(0, 1000) })}
              rows={2}
              mono={false}
              // i18n-ignore: an example address, not a text
              placeholder="https://example.com"
            />
            <p className="muted">{t("tools.pdf.qrHint")}</p>
          </>
        )}
        {(op === "add_image" || op === "add_qr") && (
          <Row>
            <Pick
              label={t("tools.pdf.position")}
              value={o.position}
              options={(["bottom-right", "bottom-left", "bottom-center", "top-right", "top-left", "top-center", "center"] as const).map(
                (p) => [p, t(`tools.pdf.pos.${p}` as MessageKey)] as const,
              )}
              onChange={(v) => set({ position: v })}
            />
            <NumberInput label={t("tools.pdf.imageWidth")} value={o.width} min={5} max={500} onChange={(v) => set({ width: v })} />
            <NumberInput label={t("tools.pdf.margin")} value={o.margin} min={0} max={100} onChange={(v) => set({ margin: v })} />
            <NumberInput label={t("tools.pdf.opacity")} value={o.opacity} min={5} max={100} onChange={(v) => set({ opacity: v })} />
            <NumberInput label={t("tools.pdf.rotation")} value={o.rotation} min={-180} max={180} onChange={(v) => set({ rotation: v })} />
          </Row>
        )}
        {op === "merge" && !(twoPdfs && o.interleave) && <Check label={t("tools.pdf.mergeToc")} checked={o.toc} onChange={(v) => set({ toc: v })} />}
        {twoPdfs && (
          <>
            <Row>
              <Check label={t("tools.pdf.interleave")} checked={o.interleave} onChange={(v) => set({ interleave: v })} />
              {o.interleave && <Check label={t("tools.pdf.reverseBacks")} checked={o.reverseBacks} onChange={(v) => set({ reverseBacks: v })} />}
            </Row>
            {o.interleave && <p className="muted">{t("tools.pdf.interleaveHint")}</p>}
          </>
        )}
        {op === "insert" && (
          <>
            <Row>
              <NumberInput label={t("tools.pdf.insertAfter")} value={o.after} min={0} max={10000} onChange={(v) => set({ after: v })} />
            </Row>
            <TextBox label={t("tools.pdf.insertWhich")} value={o.spec} onChange={(v) => set({ spec: v })} rows={1} placeholder={t("tools.pdf.all")} />
            <p className="muted">{t("tools.pdf.insertNote")}</p>
          </>
        )}
        {op === "sign" && (
          <>
            <p className="muted">{t("tools.pdf.signHint")}</p>
            {pluginOn("ondertekenen") && (
              <p className="muted">
                {t("tools.pdf.signEid")} <Link to="/ondertekenen">{t("tools.pdf.signEidLink")}</Link>
              </p>
            )}
            <SignaturePad onChange={setImage} />
            <Row>
              <FileButton label={t("tools.pdf.signUpload")} accept={ACCEPT_IMG} onFile={(f) => setImage(f)} />
              {image && image.name !== "handtekening.png" && <span className="muted">{image.name}</span>}
            </Row>
            <Row>
              <Pick
                label={t("tools.pdf.position")}
                value={o.position}
                options={(["bottom-right", "bottom-left", "bottom-center", "top-right", "top-left", "center"] as const).map(
                  (p) => [p, t(`tools.pdf.pos.${p}` as MessageKey)] as const,
                )}
                onChange={(v) => set({ position: v })}
              />
              <NumberInput label={t("tools.pdf.imageWidth")} value={o.width} min={5} max={500} onChange={(v) => set({ width: v })} />
              <NumberInput label={t("tools.pdf.margin")} value={o.margin} min={0} max={100} onChange={(v) => set({ margin: v })} />
            </Row>
          </>
        )}
        {op === "split" && (
          <>
            <Row>
              <Pick
                label={t("tools.pdf.splitMode")}
                value={o.mode}
                options={[
                  ["each", t("tools.pdf.splitEach")],
                  ["every", t("tools.pdf.splitEvery")],
                  ["parts", t("tools.pdf.splitParts")],
                  ["ranges", t("tools.pdf.splitRanges")],
                  ["bookmarks", t("tools.pdf.splitBookmarks")],
                  ["blank", t("tools.pdf.splitBlank")],
                  ["size", t("tools.pdf.splitSize")],
                ]}
                onChange={(v) => set({ mode: v })}
              />
              {o.mode === "parts" && <NumberInput label={t("tools.pdf.splitPartsN")} value={o.parts} min={2} max={100} onChange={(v) => set({ parts: v })} />}
              {o.mode === "blank" && (
                <>
                  <Pick
                    label={t("tools.pdf.blankLevel")}
                    value={o.level}
                    options={[
                      [0.1, t("tools.pdf.blankStrict")],
                      [0.5, t("tools.pdf.blankNormal")],
                      [2, t("tools.pdf.blankLoose")],
                    ]}
                    onChange={(v) => set({ level: v })}
                  />
                  <Check label={t("tools.pdf.blankIgnoreText")} checked={o.ignoreText} onChange={(v) => set({ ignoreText: v })} />
                </>
              )}
              {o.mode === "size" && <NumberInput label={t("tools.pdf.splitMb")} value={o.maxMb} min={1} max={500} onChange={(v) => set({ maxMb: v })} />}
              {o.mode === "every" && <NumberInput label={t("tools.pdf.splitN")} value={o.n} min={1} max={1000} onChange={(v) => set({ n: v })} />}
              {o.mode === "bookmarks" && <NumberInput label={t("tools.pdf.splitLevel")} value={o.bmLevel} min={1} max={3} onChange={(v) => set({ bmLevel: v })} />}
            </Row>
            {o.mode === "ranges" && (
              <TextBox label={t("tools.pdf.splitSpec")} value={o.spec} onChange={(v) => set({ spec: v })} rows={1} placeholder="1-3, 4-10, 11-" />
            )}
            {o.mode === "blank" && <p className="muted">{t("tools.pdf.splitBlankHint")}</p>}
          </>
        )}
        {op === "rotate" && (
          <Row>
            <Pick
              label={t("tools.pdf.angle")}
              value={o.angle}
              options={[
                [90, t("tools.pdf.angle90")],
                [180, t("tools.pdf.angle180")],
                [270, t("tools.pdf.angle270")],
              ]}
              onChange={(v) => set({ angle: v })}
            />
            <TextBox label={t("tools.pdf.specWhich")} value={o.spec} onChange={(v) => set({ spec: v })} rows={1} placeholder={t("tools.pdf.all")} />
          </Row>
        )}
        {op === "rotate" && Object.keys(o.turns).length > 0 && (
          <Row>
            <span className="muted">{t("tools.pdf.turnsActive", { n: Object.keys(o.turns).length })}</span>
            <Button variant="ghost" onClick={() => set({ turns: {} })}>
              {t("tools.pdf.turnsReset")}
            </Button>
          </Row>
        )}
        {op === "strip_meta" && <p className="muted">{t("tools.pdf.stripMetaHint")}</p>}
        {op === "protect" && (
          <>
            <TextBox label={t("tools.pdf.userPw")} value={o.userPw} onChange={(v) => set({ userPw: v })} rows={1} />
            <TextBox label={t("tools.pdf.ownerPw")} value={o.ownerPw} onChange={(v) => set({ ownerPw: v })} rows={1} />
            <Row>
              {(["print", "copy", "modify", "annotate", "forms"] as const).map((k) => (
                <Check key={k} label={t(`tools.pdf.perm.${k}` as MessageKey)} checked={o.perms[k]} onChange={(v) => set({ perms: { ...o.perms, [k]: v } })} />
              ))}
            </Row>
            <p className="muted">{t("tools.pdf.protectHint")}</p>
          </>
        )}
        {op === "metadata" && (
          <>
            {META_FIELDS.map((k) => (
              <TextBox key={k} label={t(`tools.pdf.meta.${k}` as MessageKey)} value={o.meta[k]} onChange={(v) => set({ meta: { ...o.meta, [k]: v } })} rows={1} mono={false} />
            ))}
            <p className="muted">{t("tools.pdf.metaHint")}</p>
            <Row>
              <TextBox label={t("tools.pdf.metaCreated")} value={o.created} onChange={(v) => set({ created: v })} rows={1} placeholder="2026-12-28 14:05" />
              <TextBox label={t("tools.pdf.metaModified")} value={o.modified} onChange={(v) => set({ modified: v })} rows={1} placeholder="2026-12-28" />
            </Row>
            <TextBox label={t("tools.pdf.metaCustom")} value={o.customText} onChange={(v) => set({ customText: v })} rows={3} mono={false} placeholder={t("tools.pdf.metaCustomPlaceholder")} />
            <p className="muted">{t("tools.pdf.metaMoreHint")}</p>
          </>
        )}
        {op === "repair" && <p className="muted">{t("tools.pdf.repairHint")}</p>}
        {op === "sanitize" && (
          <Row>
            <Check label={t("tools.pdf.clean.js")} checked={o.js} onChange={(v) => set({ js: v })} />
            <Check label={t("tools.pdf.clean.files")} checked={o.files} onChange={(v) => set({ files: v })} />
            <Check label={t("tools.pdf.clean.links")} checked={o.links} onChange={(v) => set({ links: v })} />
            <Check label={t("tools.pdf.clean.xmp")} checked={o.xmp} onChange={(v) => set({ xmp: v })} />
            <Check label={t("tools.pdf.clean.fonts")} checked={o.fonts} onChange={(v) => set({ fonts: v })} />
          </Row>
        )}
        {op === "remove_annots" && <Check label={t("tools.pdf.annotsForms")} checked={o.forms} onChange={(v) => set({ forms: v })} />}
        {op === "overlay" && (
          <>
            <Row>
              <Pick
                label={t("tools.pdf.overlayMode")}
                value={o.overlayMode}
                options={[
                  ["over", t("tools.pdf.overlayOver")],
                  ["under", t("tools.pdf.overlayUnder")],
                ]}
                onChange={(v) => set({ overlayMode: v })}
              />
              <Pick
                label={t("tools.pdf.overlayRepeat")}
                value={o.repeat}
                options={[
                  ["cycle", t("tools.pdf.repeatCycle")],
                  ["first", t("tools.pdf.repeatFirst")],
                  ["once", t("tools.pdf.repeatOnce")],
                ]}
                onChange={(v) => set({ repeat: v })}
              />
              {used.length > 2 && (
                <Pick
                  label={t("tools.pdf.overlayOrder")}
                  value={o.overlayOrder}
                  options={[
                    ["sequence", t("tools.pdf.overlaySequence")],
                    ["interleave", t("tools.pdf.overlayInterleave")],
                  ]}
                  onChange={(v) => set({ overlayOrder: v })}
                />
              )}
            </Row>
            <p className="muted">{t("tools.pdf.overlayHint")}</p>
          </>
        )}
        {op === "single_page" && <p className="muted">{t("tools.pdf.singleHint")}</p>}
        {op === "attach" && (
          <>
            <Check label={t("tools.pdf.portfolio")} checked={o.portfolio} onChange={(v) => set({ portfolio: v })} />
            <p className="muted">{t("tools.pdf.attachHint")}</p>
          </>
        )}
        {op === "recolor" && (
          <>
            <Row>
              <Pick
                label={t("tools.pdf.recolorMode")}
                value={o.recolor}
                options={[
                  ["invert", t("tools.pdf.recolor.invert")],
                  ["gray", t("tools.pdf.recolor.gray")],
                  ["bw", t("tools.pdf.recolor.bw")],
                  ["sepia", t("tools.pdf.recolor.sepia")],
                  ["contrast", t("tools.pdf.recolor.contrast")],
                  ["adjust", t("tools.pdf.recolor.adjust")],
                  ["custom", t("tools.pdf.recolor.custom")],
                ]}
                onChange={(v) => set({ recolor: v })}
              />
              {o.recolor === "bw" && <NumberInput label={t("tools.pdf.threshold")} value={o.threshold} min={1} max={254} onChange={(v) => set({ threshold: v })} />}
              <NumberInput label={t("tools.pdf.dpi")} value={o.dpi} min={50} max={300} onChange={(v) => set({ dpi: v })} />
            </Row>
            {o.recolor === "adjust" && (
              <Row>
                {(["brightness", "contrast", "saturation", "red", "green", "blue"] as const).map((k) => (
                  <NumberInput key={k} label={t(`tools.pdf.adjust.${k}` as MessageKey)} value={o[k]} min={0} max={300} onChange={(v) => set({ [k]: v } as Partial<Opts>)} />
                ))}
              </Row>
            )}
            {o.recolor === "custom" && (
              <Row>
                <ColorInput label={t("tools.pdf.inkColor")} value={o.ink} onChange={(v) => set({ ink: v })} />
                <ColorInput label={t("tools.pdf.paperColor")} value={o.paperColor} onChange={(v) => set({ paperColor: v })} />
              </Row>
            )}
            <p className="muted">{t("tools.pdf.rasterHint")}</p>
          </>
        )}
        {op === "scan" && (
          <>
            <Row>
              <Pick
                label={t("tools.pdf.scanStrength")}
                value={o.scanStrength}
                options={[
                  ["licht", t("tools.pdf.scan.licht")],
                  ["normaal", t("tools.pdf.scan.normaal")],
                  ["sterk", t("tools.pdf.scan.sterk")],
                ]}
                onChange={(v) => set({ scanStrength: v })}
              />
              <Check label={t("tools.pdf.scanColor")} checked={o.scanColor} onChange={(v) => set({ scanColor: v })} />
              <NumberInput label={t("tools.pdf.dpi")} value={o.dpi} min={72} max={300} onChange={(v) => set({ dpi: v })} />
            </Row>
            <p className="muted">{t("tools.pdf.rasterHint")}</p>
          </>
        )}
        {op === "remove_images" && <p className="muted">{t("tools.pdf.removeImagesHint")}</p>}
        {op === "javascript" && <p className="muted">{t("tools.pdf.javascriptHint")}</p>}
        {op === "export" && (
          <>
            <Pick
              label={t("tools.pdf.format")}
              value={o.exportFormat}
              options={[
                ["docx", "Word (.docx)"],
                ["xlsx", "Excel (.xlsx)"],
                ["csv", "CSV"],
                ["html", "HTML"],
                ["md", "Markdown"],
                ["rtf", "RTF"],
                ["odt", "OpenDocument (.odt)"],
                ["epub", "EPUB (e-reader)"],
              ]}
              onChange={(v) => set({ exportFormat: v })}
            />
            <p className="muted">{t("tools.pdf.exportHint")}</p>
          </>
        )}
        {op === "attachments" && <p className="muted">{t("tools.pdf.attachmentsHint")}</p>}
        {op === "bookmarks" && (
          <>
            <TextBox label={t("tools.pdf.tocLabel")} value={o.tocText} onChange={(v) => set({ tocText: v })} rows={12} placeholder={t("tools.pdf.tocPlaceholder")} />
            {parseToc(o.tocText) === null ? <p className="error">{t("tools.pdf.tocInvalid")}</p> : <p className="muted">{t("tools.pdf.tocHint")}</p>}
          </>
        )}
        {op === "redact" && (
          <>
            <TextBox label={t("tools.pdf.redactTerms")} value={o.text} onChange={(v) => set({ text: v })} rows={4} mono={false} placeholder={t("tools.pdf.redactPlaceholder")} />
            <Row>
              <Check label={t("tools.pdf.matchCase")} checked={o.matchCase} onChange={(v) => set({ matchCase: v })} />
              {!o.regex && <Check label={t("tools.pdf.wholeWords")} checked={o.wholeWords} onChange={(v) => set({ wholeWords: v })} />}
              <Check label={t("tools.pdf.regex")} checked={o.regex} onChange={(v) => set({ regex: v })} />
              <ColorInput label={t("tools.pdf.redactColor")} value={o.color} onChange={(v) => set({ color: v })} />
            </Row>
            {o.regex && <p className="muted">{t("tools.pdf.regexHint")}</p>}
            <TextBox label={t("tools.pdf.redactPages")} value={o.redactPages} onChange={(v) => set({ redactPages: v })} rows={1} placeholder="2, 5-7" />
            <p className="muted">{t("tools.pdf.redactHint")}</p>
            <RedactBoxes source={pages !== null ? (used[0] ?? null) : null} password={o.password} pages={pages} value={o.boxes} onChange={(boxes) => set({ boxes })} />
          </>
        )}
        {op === "compress" && (
          <>
            <Row>
              <Pick
                label={t("tools.pdf.compressMode")}
                value={o.compressMode}
                options={[
                  ["images", t("tools.pdf.compressImages")],
                  ["pages", t("tools.pdf.compressPages")],
                ]}
                onChange={(v) => set({ compressMode: v })}
              />
              <Pick
                label={t("tools.pdf.level")}
                value={o.target ? "target" : `${o.dpi}-${o.quality}`}
                options={[
                  ["150-80", t("tools.pdf.levelLight")],
                  ["120-70", t("tools.pdf.levelMedium")],
                  ["90-55", t("tools.pdf.levelStrong")],
                  ["target", t("tools.pdf.levelTarget")],
                ]}
                onChange={(v) => {
                  if (v === "target") return set({ target: true });
                  const [dpi, quality] = v.split("-").map(Number);
                  set({ dpi, quality, target: false });
                }}
              />
              {o.target && (
                <>
                  <NumberInput label={t("tools.pdf.targetSize")} value={o.targetSize} min={1} max={100000} onChange={(v) => set({ targetSize: v })} />
                  <Pick
                    label={t("tools.pdf.targetUnit")}
                    value={o.targetUnit}
                    options={[
                      ["kb", "kB"],
                      ["mb", "MB"],
                    ]}
                    onChange={(v) => set({ targetUnit: v })}
                  />
                </>
              )}
              <Check label={t("tools.pdf.compressGray")} checked={o.gray} onChange={(v) => set({ gray: v })} />
            </Row>
            <p className="muted">{o.compressMode === "images" ? t("tools.pdf.compressNoteImages") : t("tools.pdf.compressNote")}</p>
          </>
        )}
        {op === "images" && (
          <Row>
            <Pick
              label={t("tools.pdf.paper")}
              value={o.paper}
              options={[...(["a3", "a4", "a5", "letter", "legal"] as const).map((x) => [x, paperName(x)] as const), ["fit", t("tools.pdf.paperFit")] as const]}
              onChange={(v) => set({ paper: v })}
            />
            {o.paper !== "fit" && (
              <>
                <NumberInput label={t("tools.pdf.margin")} value={o.margin} min={0} max={50} onChange={(v) => set({ margin: v })} />
                <Check label={t("tools.pdf.landscape")} checked={o.landscape} onChange={(v) => set({ landscape: v })} />
              </>
            )}
          </Row>
        )}
        {op === "images" && <p className="muted">{t("tools.pdf.imagesHint")}</p>}
        {op === "to_images" && (
          <Row>
            <Pick
              label={t("tools.pdf.imgOut")}
              value={o.imgOut}
              options={[
                ["pages", t("tools.pdf.imgOutPages")],
                ["tiff", t("tools.pdf.imgOutTiff")],
                ["cbz", t("tools.pdf.imgOutCbz")],
              ]}
              onChange={(v) => set({ imgOut: v })}
            />
            {o.imgOut !== "tiff" && (
              <Pick
                label={t("tools.pdf.format")}
                value={o.format}
                options={[
                  ["png", "PNG"],
                  ["jpg", "JPG"],
                  ["webp", "WebP"],
                  ["tiff", "TIFF"],
                  ["gif", "GIF"],
                  ["bmp", "BMP"],
                ]}
                onChange={(v) => set({ format: v })}
              />
            )}
            <Pick
              label={t("tools.pdf.imgColor")}
              value={o.imgColor}
              options={[
                ["color", t("tools.pdf.imgColors.color")],
                ["gray", t("tools.pdf.imgColors.gray")],
                ["bw", t("tools.pdf.imgColors.bw")],
              ]}
              onChange={(v) => set({ imgColor: v })}
            />
            <Pick
              label={t("tools.pdf.dpi")}
              value={o.dpi}
              options={[
                [72, "72"],
                [150, "150"],
                [300, "300"],
              ]}
              onChange={(v) => set({ dpi: v })}
            />
            <TextBox label={t("tools.pdf.specWhich")} value={o.spec} onChange={(v) => set({ spec: v })} rows={1} placeholder={t("tools.pdf.all")} />
          </Row>
        )}
        {(op === "numbers" || op === "watermark") && (
          <>
            <TextBox label={op === "numbers" ? t("tools.pdf.numberText") : t("tools.pdf.watermarkText")} value={o.text} onChange={(v) => set({ text: v })} rows={1} mono={false} />
            <p className="muted">{t("tools.pdf.numberHint")}</p>
            <Row>
              <Pick
                label={t("tools.pdf.position")}
                value={o.position}
                options={SPOTS.map((p) => [p, t(`tools.pdf.pos.${p}` as MessageKey)] as const)}
                onChange={(v) => set({ position: v })}
              />
              <NumberInput label={t("tools.pdf.margin")} value={o.margin} min={0} max={200} onChange={(v) => set({ margin: v })} />
              <NumberInput label={t("tools.pdf.fontSize")} value={o.size} min={6} max={200} onChange={(v) => set({ size: v })} />
              {op === "numbers" ? (
                <>
                  <NumberInput label={t("tools.pdf.startAt")} value={o.start} min={0} max={100000} onChange={(v) => set({ start: v })} />
                  <NumberInput label={t("tools.pdf.digits")} value={o.digits} min={1} max={12} onChange={(v) => set({ digits: v })} />
                </>
              ) : (
                <NumberInput label={t("tools.pdf.opacity")} value={o.opacity} min={5} max={100} onChange={(v) => set({ opacity: v })} />
              )}
            </Row>
            <Row>
              <Pick
                label={t("tools.pdf.font")}
                value={o.font}
                options={[
                  ["helvetica", "Helvetica"],
                  ["times", "Times"],
                  ["courier", "Courier"],
                ]}
                onChange={(v) => set({ font: v })}
              />
              <Check label={t("tools.pdf.bold")} checked={o.bold} onChange={(v) => set({ bold: v })} />
              <ColorInput label={t("tools.pdf.color")} value={o.color} onChange={(v) => set({ color: v })} />
              {op === "watermark" && (
                <>
                  <Pick
                    label={t("tools.pdf.slant")}
                    value={o.slant}
                    options={[
                      ["auto", t("tools.pdf.slantAuto")],
                      ["flat", t("tools.pdf.slantFlat")],
                      ["own", t("tools.pdf.slantOwn")],
                    ]}
                    onChange={(v) => set({ slant: v })}
                  />
                  {o.slant === "own" && <NumberInput label={t("tools.pdf.rotation")} value={o.rotation} min={-180} max={180} onChange={(v) => set({ rotation: v })} />}
                  <Check label={t("tools.pdf.tile")} checked={o.tile} onChange={(v) => set({ tile: v })} />
                </>
              )}
            </Row>
            <TextBox label={t("tools.pdf.specWhich")} value={o.spec} onChange={(v) => set({ spec: v })} rows={1} placeholder={t("tools.pdf.all")} />
          </>
        )}
        {op !== "images" && op !== "ocr" && (
          <TextBox
            label={op === "unlock" ? t("tools.pdf.password") : t("tools.pdf.passwordIf")}
            value={o.password}
            onChange={(v) => set({ password: v })}
            rows={1}
          />
        )}
      </section>

      <Row>
        <Button
          variant="primary"
          icon={op === "inspect" ? "search" : "download"}
          busy={busy === "download"}
          disabled={!ready || busy !== null}
          onClick={() => void run(false)}
        >
          {op === "inspect" ? t("tools.pdf.inspectRun") : t("tools.pdf.download")}
        </Button>
        {fromFiles && op !== "inspect" && (
          <Button icon="folder" busy={busy === "save"} disabled={!ready || busy !== null} onClick={() => void run(true)}>
            {t("tools.pdf.save")}
          </Button>
        )}
        {!NO_STEP.has(op) && <AddStep step={() => ({ tool: op, ...request(op, o) })} disabled={!stepReady} />}
      </Row>
      {busy && <p className="muted">{t("tools.pdf.busy")}</p>}
      {error && <p role="alert">{error}</p>}
      {report && <ReportView report={report} />}
      {saved.length > 0 && (
        <ul className="tools-pdf-saved">
          {saved.map((n) => (
            <li key={n.id}>
              <Link to={nodeHref(n)}>{n.name}</Link>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function ReportView({ report: r }: { report: Report }): JSX.Element {
  const yes = (v: boolean) => (v ? t("tools.pdf.yes") : t("tools.pdf.no"));
  const rows: [string, string][] = [
    [t("tools.pdf.inspect.pages"), String(r.pages)],
    [t("tools.pdf.inspect.version"), r.version ? `PDF ${Math.floor(r.version / 10)}.${r.version % 10}` : "?"],
    ...Object.entries(r.metadata).map(([k, v]) => [k, v] as [string, string]),
    [t("tools.pdf.inspect.sizes"), r.page_sizes.map((x) => `${x.size} (${x.count}×)`).join(", ")],
    [t("tools.pdf.inspect.encrypted"), yes(r.encrypted)],
    [t("tools.pdf.inspect.form"), r.form ?? t("tools.pdf.no")],
    [t("tools.pdf.inspect.signatures"), String(r.signatures)],
    [t("tools.pdf.inspect.attachments"), String(r.attachments)],
    [t("tools.pdf.inspect.tagged"), yes(r.tagged)],
  ];
  if (r.permissions) {
    const denied = Object.entries(r.permissions)
      .filter(([, ok]) => !ok)
      .map(([k]) => k);
    rows.push([t("tools.pdf.inspect.denied"), denied.length ? denied.join(", ") : t("tools.pdf.inspect.none")]);
  }
  return (
    <section className="tools-pdf-report" aria-label={t("tools.pdf.inspectTitle")}>
      <table className="tools-table">
        <tbody>
          {rows.map(([k, v]) => (
            <tr key={k}>
              <th scope="row">{k}</th>
              <td>{v}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h4>{t("tools.pdf.inspect.fonts")}</h4>
      {r.fonts.length ? (
        <ul>
          {r.fonts.map((f) => (
            <li key={f.name}>
              {f.name} <span className="muted">{f.embedded ? t("tools.pdf.inspect.embedded") : t("tools.pdf.inspect.notEmbedded")}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">{t("tools.pdf.inspect.noFonts")}</p>
      )}
      {r.fonts_partial && <p className="muted">{t("tools.pdf.inspect.fontsPartial")}</p>}
      {r.toc.length > 0 && (
        <>
          <h4>{t("tools.pdf.inspect.toc")}</h4>
          <ul>
            {r.toc.map((x, i) => (
              <li key={i} style={{ marginInlineStart: `${x.level}rem` }}>
                {x.title} {x.page !== null && <span className="muted">{t("tools.pdf.inspect.page", { n: x.page })}</span>}
              </li>
            ))}
          </ul>
        </>
      )}
      {r.page_details && r.page_details.length > 0 && <PageDetails rows={r.page_details} partial={r.page_details_partial === true} />}
    </section>
  );
}

export const PdfMerge = () => <PdfTool op="merge" />;
export const PdfSplit = () => <PdfTool op="split" />;
export const PdfPages = () => <PdfTool op="pages" />;
export const PdfRemove = () => <PdfTool op="remove" />;
export const PdfRotate = () => <PdfTool op="rotate" />;
export const PdfCompress = () => <PdfTool op="compress" />;
export const PdfImages = () => <PdfTool op="images" />;
export const PdfToImages = () => <PdfTool op="to_images" />;
export const PdfNumbers = () => <PdfTool op="numbers" />;
export const PdfWatermark = () => <PdfTool op="watermark" />;
export const PdfUnlock = () => <PdfTool op="unlock" />;
export const PdfText = () => <PdfTool op="text" />;
export const PdfCrop = () => <PdfTool op="crop" />;
export const PdfNup = () => <PdfTool op="nup" />;
export const PdfScale = () => <PdfTool op="scale" />;
export const PdfBlank = () => <PdfTool op="blank" />;
export const PdfAddBlank = () => <PdfTool op="add_blank" />;
export const PdfOcr = () => <PdfTool op="ocr" />;
export const PdfExtractImages = () => <PdfTool op="extract_images" />;
export const PdfAddImage = () => <PdfTool op="add_image" />;
export const PdfSign = () => <PdfTool op="sign" />;
export const PdfInsert = () => <PdfTool op="insert" />;
export const PdfFlatten = () => <PdfTool op="flatten" />;
export const PdfRedact = () => <PdfTool op="redact" />;
export const PdfStripMeta = () => <PdfTool op="strip_meta" />;
export const PdfInspect = () => <PdfTool op="inspect" />;
export const PdfProtect = () => <PdfTool op="protect" />;
export const PdfMetadata = () => <PdfTool op="metadata" />;
export const PdfRepair = () => <PdfTool op="repair" />;
export const PdfSanitize = () => <PdfTool op="sanitize" />;
export const PdfRemoveAnnots = () => <PdfTool op="remove_annots" />;
export const PdfOverlay = () => <PdfTool op="overlay" />;
export const PdfBookmarks = () => <PdfTool op="bookmarks" />;
export const PdfExport = () => <PdfTool op="export" />;
export const PdfRecolor = () => <PdfTool op="recolor" />;
export const PdfScan = () => <PdfTool op="scan" />;
export const PdfRemoveImages = () => <PdfTool op="remove_images" />;
export const PdfJavascript = () => <PdfTool op="javascript" />;
export const PdfAttach = () => <PdfTool op="attach" />;
export const PdfAttachments = () => <PdfTool op="attachments" />;
export const PdfSinglePage = () => <PdfTool op="single_page" />;
export const PdfAutoRotate = () => <PdfTool op="auto_rotate" />;
export const PdfDeskew = () => <PdfTool op="deskew" />;
export const PdfSections = () => <PdfTool op="sections" />;
export const PdfRename = () => <PdfTool op="rename" />;
export const PdfUnlockForms = () => <PdfTool op="unlock_forms" />;
export const PdfRemoveSignatures = () => <PdfTool op="remove_signatures" />;
export const PdfRemoveAttachments = () => <PdfTool op="remove_attachments" />;
export const PdfFormFill = () => <PdfTool op="form_fill" />;
export const PdfAddQr = () => <PdfTool op="add_qr" />;
export const PdfAddText = () => <PdfTool op="add_text" />;
