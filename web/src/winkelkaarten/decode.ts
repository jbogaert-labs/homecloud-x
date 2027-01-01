// Een code lezen uit beeld: eerst de lezer van de browser zelf (BarcodeDetector: Chrome op
// Android en macOS), anders @zxing/library (Apache-2.0, een eigen chunk). Beide geven het
// codetype mee; alleen een nummer dat in dat type past, telt.

import {
  AztecCodeReader,
  BarcodeFormat,
  BinaryBitmap,
  DataMatrixReader,
  DecodeHintType,
  GlobalHistogramBinarizer,
  HybridBinarizer,
  InvertedLuminanceSource,
  type LuminanceSource,
  MultiFormatOneDReader,
  PDF417Reader,
  QRCodeReader,
  type Reader,
  RGBLuminanceSource,
} from "@zxing/library";
import { type Code, normal } from "./codes";

export interface Scan {
  code: Code;
  number: string;
}

export interface Pixels {
  width: number;
  height: number;
  data: Uint8ClampedArray;
}

const FORMATS: readonly (readonly [BarcodeFormat, Code])[] = [
  [BarcodeFormat.EAN_13, "ean13"],
  [BarcodeFormat.EAN_8, "ean8"],
  [BarcodeFormat.CODE_128, "code128"],
  [BarcodeFormat.CODE_39, "code39"],
  [BarcodeFormat.ITF, "itf"],
  [BarcodeFormat.QR_CODE, "qr"],
  [BarcodeFormat.AZTEC, "aztec"],
  [BarcodeFormat.PDF_417, "pdf417"],
  [BarcodeFormat.DATA_MATRIX, "datamatrix"],
];

function accept(code: Code | undefined, number: string): Scan | null {
  if (!code) return null;
  try {
    return { code, number: normal(code, number) };
  } catch {
    return null;
  }
}

function gray({ width, height, data }: Pixels): Uint8ClampedArray {
  const out = new Uint8ClampedArray(width * height);
  for (let i = 0, j = 0; j < out.length; i += 4, j++) {
    // Doorzichtig is wit: een PNG met alleen zwarte vakjes
    const a = data[i + 3] / 255;
    out[j] = (0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2]) * a + 255 * (1 - a);
  }
  return out;
}

function quarterTurn(src: Uint8ClampedArray, width: number, height: number): Uint8ClampedArray {
  const out = new Uint8ClampedArray(src.length);
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) out[x * height + (height - 1 - y)] = src[y * width + x];
  return out;
}

/** thorough: ook gekanteld en omgekeerd (licht op donker), voor een foto. */
export function readPixels(image: Pixels, thorough = false): Scan | null {
  const hints = new Map<DecodeHintType, unknown>([[DecodeHintType.POSSIBLE_FORMATS, FORMATS.map(([f]) => f)]]);
  if (thorough) hints.set(DecodeHintType.TRY_HARDER, true);
  // Niet MultiFormatReader: die schrijft voor elk beeld zonder code een waarschuwing in de console
  const centred: Reader[] = [new DataMatrixReader(), new AztecCodeReader()];
  const all: Reader[] = [new QRCodeReader(), ...centred, new PDF417Reader(), new MultiFormatOneDReader(hints)];
  const both = thorough ? [HybridBinarizer, GlobalHistogramBinarizer] : [HybridBinarizer];
  const attempt = (source: LuminanceSource, readers = all, binarizers = both): Scan | null => {
    for (const binarizer of binarizers) {
      const bitmap = new BinaryBitmap(new binarizer(source));
      for (const reader of readers) {
        try {
          const r = reader.decode(bitmap, hints);
          const hit = accept(FORMATS.find(([f]) => f === r.getBarcodeFormat())?.[1], r.getText());
          if (hit) return hit;
        } catch {
          // niet dit type, of niets in dit beeld
        }
      }
    }
    return null;
  };
  const { width, height } = image;
  const lum = gray(image);
  const source = new RGBLuminanceSource(lum, width, height);
  const hit = attempt(source);
  if (hit || !thorough) return hit;
  // Data Matrix en Aztec worden alleen gevonden als het midden van het beeld in de code ligt: schuif
  // dat midden over de foto (een schermafbeelding heeft de code vaak bovenaan)
  for (const fy of [1 / 4, 3 / 8, 1 / 2, 5 / 8, 3 / 4]) {
    for (const fx of [1 / 2, 1 / 3, 2 / 3]) {
      const w = Math.floor(2 * width * Math.min(fx, 1 - fx));
      const h = Math.floor(2 * height * Math.min(fy, 1 - fy));
      const part = source.crop(Math.floor(width * fx - w / 2), Math.floor(height * fy - h / 2), w, h);
      const found = attempt(part, centred, [HybridBinarizer]);
      if (found) return found;
    }
  }
  return attempt(new RGBLuminanceSource(quarterTurn(lum, width, height), height, width)) ?? attempt(new InvertedLuminanceSource(source));
}

// --- de browser zelf ------------------------------------------------------------------------

interface Detector {
  detect(source: CanvasImageSource): Promise<{ rawValue: string; format: string }[]>;
}
interface DetectorClass {
  new (o: { formats: string[] }): Detector;
  getSupportedFormats(): Promise<string[]>;
}

const NATIVE: Record<string, Code> = {
  ean_13: "ean13",
  upc_a: "ean13",
  ean_8: "ean8",
  code_128: "code128",
  code_39: "code39",
  itf: "itf",
  qr_code: "qr",
  aztec: "aztec",
  pdf417: "pdf417",
  data_matrix: "datamatrix",
};

let native: Promise<Detector | null> | undefined;

function detector(): Promise<Detector | null> {
  native ??= (async () => {
    const C = (globalThis as unknown as { BarcodeDetector?: DetectorClass }).BarcodeDetector;
    if (!C) return null;
    try {
      const formats = (await C.getSupportedFormats()).filter((f) => f in NATIVE);
      return formats.length ? new C({ formats }) : null;
    } catch {
      return null;
    }
  })();
  return native;
}

async function readNative(source: HTMLCanvasElement): Promise<Scan | null> {
  const d = await detector();
  const hits = d ? await d.detect(source).catch(() => []) : [];
  for (const h of hits) {
    const hit = accept(NATIVE[h.format], h.rawValue);
    if (hit) return hit;
  }
  return null;
}

function draw(source: CanvasImageSource, width: number, height: number, max: number): HTMLCanvasElement {
  const f = Math.min(1, max / Math.max(width, height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(width * f));
  canvas.height = Math.max(1, Math.round(height * f));
  const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(source, 0, 0, canvas.width, canvas.height);
  return canvas;
}

async function readCanvas(canvas: HTMLCanvasElement, thorough: boolean): Promise<Scan | null> {
  return (await readNative(canvas)) ?? readPixels(canvas.getContext("2d")!.getImageData(0, 0, canvas.width, canvas.height), thorough);
}

/** Eén beeld van de camera. */
export function readVideo(video: HTMLVideoElement): Promise<Scan | null> {
  return readCanvas(draw(video, video.videoWidth, video.videoHeight, 1000), false);
}

/** Een foto of schermafbeelding, op een paar groottes: een grote foto van een kleine code leest
 * beter verkleind, een kleine code in een groot beeld juist niet. */
export async function readPhoto(file: Blob): Promise<Scan | null> {
  const image = await createImageBitmap(file, { imageOrientation: "from-image" });
  try {
    for (const max of [1200, 2400, 600]) {
      const hit = await readCanvas(draw(image, image.width, image.height, max), true);
      if (hit) return hit;
    }
    return null;
  } finally {
    image.close();
  }
}
