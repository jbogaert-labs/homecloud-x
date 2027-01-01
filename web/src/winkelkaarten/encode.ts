// Een kaartnummer → de vakjes van zijn code. bwip-js (MIT) maakt het symbool; wij vangen de
// vakjes op in een raster van 1 pixel per module, zodat CodeView elke module op een heel aantal
// beeldpunten tekent. Een balk van 2,5 beeldpunt wordt anders ongelijk en scant slecht.
// Alleen laden als er een kaart op het scherm komt: een eigen chunk.

import { azteccode, code128, code39, datamatrix, type DrawingContext, ean13, ean8, interleaved2of5, pdf417, qrcode, type RenderOptions } from "bwip-js/browser";
import { type Code, normal } from "./codes";

export interface Matrix {
  width: number;
  height: number;
  /** Rij na rij, 1 = zwart */
  cells: Uint8Array;
  /** Een streepjescode: één rij, zo hoog te tekenen als er plaats is */
  linear: boolean;
  /** De witte rand die een scanner nodig heeft, in modules */
  quiet: number;
}

type Encoder = (opts: RenderOptions, drawing: DrawingContext<Matrix>) => Matrix;

const ENCODERS: Record<Code, { make: Encoder; quiet: number; options?: Partial<RenderOptions> & Record<string, unknown> }> = {
  ean13: { make: ean13, quiet: 12 },
  ean8: { make: ean8, quiet: 12 },
  code128: { make: code128, quiet: 12 },
  code39: { make: code39, quiet: 12 },
  itf: { make: interleaved2of5, quiet: 12 },
  qr: { make: qrcode, quiet: 4, options: { eclevel: "M" } },
  aztec: { make: azteccode, quiet: 2 },
  pdf417: { make: pdf417, quiet: 4 },
  datamatrix: { make: datamatrix, quiet: 2 },
};

/** Vangt wat bwip-js tekent op als vakjes. Bij schaal 1 liggen alle randen op hele getallen. */
class Raster implements DrawingContext<Matrix> {
  private width = 0;
  private height = 0;
  private cells = new Uint8Array(0);
  private paths: [number, number][][] = [];

  constructor(
    private readonly linear: boolean,
    private readonly quiet: number,
  ) {}

  scale(): [number, number] {
    return [1, 1];
  }
  measure(): { width: number; ascent: number; descent: number } {
    return { width: 0, ascent: 0, descent: 0 };
  }
  init(width: number, height: number): void {
    this.width = Math.round(width);
    this.height = Math.round(height);
    this.cells = new Uint8Array(this.width * this.height);
  }
  /** Een balk: bwip-js geeft het midden, bij een oneven breedte naar boven afgerond */
  line(x0: number, y0: number, _x1: number, y1: number, lw: number): void {
    const left = x0 - Math.ceil(lw / 2);
    const top = Math.min(y0, y1);
    const bottom = Math.max(y0, y1) + 1;
    this.paint((x, y) => x > left && x < left + lw && y > top && y < bottom);
  }
  polygon(points: [number, number][]): void {
    this.paths.push(points);
  }
  hexagon(): void {}
  ellipse(): void {}
  /** Alle veelhoeken sinds de vorige keer samen, even-oneven (een gat is een veelhoek erin) */
  fill(): void {
    const paths = this.paths;
    this.paths = [];
    this.paint((x, y) => {
      let inside = false;
      for (const p of paths) {
        for (let i = 0, j = p.length - 1; i < p.length; j = i++) {
          const [xi, yi] = p[i];
          const [xj, yj] = p[j];
          if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
        }
      }
      return inside;
    });
  }
  text(): void {}
  end(): Matrix {
    const { width, height, cells, quiet } = this;
    if (!this.linear) return { width, height, cells, linear: false, quiet };
    // Elke streepjescode begint en eindigt met een balk: de rest is rand
    const row = cells.slice(Math.floor(height / 2) * width).subarray(0, width);
    const bars = row.slice(row.indexOf(1), row.lastIndexOf(1) + 1);
    return { width: bars.length, height: 1, cells: bars, linear: true, quiet };
  }
  /** Kijkt in het midden van elk vakje */
  private paint(hit: (x: number, y: number) => boolean): void {
    for (let y = 0; y < this.height; y++) {
      for (let x = 0; x < this.width; x++) if (hit(x + 0.5, y + 0.5)) this.cells[y * this.width + x] = 1;
    }
  }
}

const LINEAR: ReadonlySet<Code> = new Set(["ean13", "ean8", "code128", "code39", "itf"]);

/** De vakjes van een kaart; CardCodeError als het nummer niet in het type past. */
export function encode(code: Code, number: string): Matrix {
  const text = normal(code, number);
  const { make, quiet, options } = ENCODERS[code];
  const linear = LINEAR.has(code);
  return make({ bcid: code, text, scale: 1, ...(linear ? { height: 1 } : {}), ...options } as RenderOptions, new Raster(linear, quiet));
}

/** De code als beeldpunten (RGBA), elke module `px` groot, met zijn witte rand. */
export function pixels(m: Matrix, px: number, linearHeight: number): { width: number; height: number; data: Uint8ClampedArray<ArrayBuffer> } {
  const width = (m.width + 2 * m.quiet) * px;
  const pad = m.quiet * px;
  const body = m.linear ? linearHeight : m.height * px;
  const height = body + 2 * (m.linear ? 2 * px : pad);
  const top = m.linear ? 2 * px : pad;
  const data = new Uint8ClampedArray(width * height * 4).fill(255);
  for (let y = 0; y < body; y++) {
    const row = m.linear ? 0 : Math.floor(y / px) * m.width;
    for (let x = 0; x < m.width * px; x++) {
      if (!m.cells[row + Math.floor(x / px)]) continue;
      const at = ((top + y) * width + pad + x) * 4;
      data[at] = data[at + 1] = data[at + 2] = 0;
    }
  }
  return { width, height, data };
}
