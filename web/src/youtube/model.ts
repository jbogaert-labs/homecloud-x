// De artiestenpagina van YouTube (api/app/youtube/artist.py): de soorten, zoeken en sorteren in wat
// geladen is, en hoeveel bladzijden de volgende vraag moet hebben. De server krijgt altijd het
// totaal aantal bladzijden per onderdeel en haalt alleen op wat hij nog niet heeft.

export const KINDS = ["album", "single", "ep", "playlist", "video"] as const;
export type Kind = (typeof KINDS)[number];
export type PartName = "releases" | "playlists" | "videos";
export type Sort = "youtube" | "title" | "newest" | "oldest" | "longest";

export interface Row {
  id: string;
  title: string;
  thumb?: string | null;
  kind?: "album" | "single" | "ep";
  year?: number | null;
  explicit?: boolean;
  count?: number | null;
  duration?: number | null;
  channel?: string;
}

export interface Part {
  items: Row[];
  pages: number;
  more: boolean;
  error: string | null;
}

export interface ArtistData {
  id: string;
  title: string;
  handle: string | null;
  channels: { id: string; title: string; kind: "official" | "topic" | "vevo" }[];
  /** Een kanaal van de artiest kon niet opgezocht worden */
  incomplete: boolean;
  releases: Part;
  playlists: Part;
  /** null: nog niet gevraagd (dat gebeurt pas bij het openen van Video's) */
  videos: Part | null;
}

export type Want = Record<PartName, number>;
export const FIRST: Want = { releases: 4, playlists: 2, videos: 0 };
/** De server geeft er per onderdeel niet meer (PAGES_MAX in app/routers/youtube.py) */
export const MAX_PAGES = 200;
/** Lijsten per vraag bij downloaden (ArtistDownload.lists in app/routers/youtube.py) */
export const DOWNLOAD_MAX = 300;

export function partOf(kind: Kind): PartName {
  return kind === "video" ? "videos" : kind === "playlist" ? "playlists" : "releases";
}

export function rowsOf(data: ArtistData, kind: Kind): Row[] {
  const items = data[partOf(kind)]?.items ?? [];
  return partOf(kind) === "releases" ? items.filter((r) => r.kind === kind) : items;
}

const plain = (s: string) =>
  s
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .toLowerCase();

/** Elk woord van de zoekterm moet in de titel, het jaar of het kanaal staan. */
export function view(rows: Row[], query: string, sort: Sort): Row[] {
  const words = plain(query).split(/\s+/).filter(Boolean);
  const out = rows.filter((r) => {
    const text = plain(`${r.title} ${r.year ?? ""} ${r.channel ?? ""}`);
    return words.every((w) => text.includes(w));
  });
  const title = (a: Row, b: Row) => a.title.localeCompare(b.title, undefined, { numeric: true, sensitivity: "base" });
  // Zonder jaar of duur achteraan, in beide richtingen
  const by = (value: (r: Row) => number | null | undefined, sign: number) => (a: Row, b: Row) => {
    const [x, y] = [value(a) ?? null, value(b) ?? null];
    if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;
    return (x - y) * sign;
  };
  if (sort === "title") return out.sort(title);
  if (sort === "newest") return out.sort(by((r) => r.year, -1));
  if (sort === "oldest") return out.sort(by((r) => r.year, 1));
  if (sort === "longest") return out.sort(by((r) => r.duration, -1));
  return out;
}

export function sortsFor(kind: Kind): Sort[] {
  if (kind === "video") return ["youtube", "title", "longest"];
  return kind === "playlist" ? ["youtube", "title"] : ["youtube", "title", "newest", "oldest"];
}

/** De volgende vraag: extra bladzijden van één onderdeel, de rest zoals hij al geladen is. */
export function nextWant(data: ArtistData, want: Want, part: PartName, extra: number): Want {
  const pages = (data[part]?.pages ?? 0) + extra;
  return { ...want, [part]: Math.min(MAX_PAGES, Math.max(1, pages)) };
}

/** Kan dit onderdeel nog verder laden? */
export function canLoad(part: Part | null): boolean {
  return part !== null && part.more && part.pages < MAX_PAGES;
}

export function batches<T>(rows: T[], size = DOWNLOAD_MAX): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < rows.length; i += size) out.push(rows.slice(i, i + size));
  return out;
}
