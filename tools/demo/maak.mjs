// Screenshots en een korte demo-opname voor de README en de documentatiesite, met verzonnen
// demo-gegevens (nooit echte data). Normaal via tools/demo/demo.sh, dat een lege server start.
//   node tools/demo/maak.mjs http://127.0.0.1:18080 docs/assets/screenshots
//   node tools/demo/maak.mjs http://127.0.0.1:18080 /tmp/video --video
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { deflateSync } from "node:zlib";

// Playwright zoals het op de machine staat (globaal of in web/node_modules)
const { chromium } = createRequire(import.meta.url)("playwright");

const base = process.argv[2] ?? "http://127.0.0.1:18080";
const out = process.argv[3] ?? "docs/assets/screenshots";
const video = process.argv.includes("--video");
const EMAIL = "admin@example.com";
const PASSWORD = "demo-wachtwoord-123";
mkdirSync(out, { recursive: true });

async function api(path, init = {}, token) {
  const r = await fetch(base + path, {
    ...init,
    headers: { "content-type": "application/json", ...(token ? { authorization: `Bearer ${token}` } : {}), ...init.headers },
  });
  if (!r.ok && r.status !== 409) throw new Error(`${path}: ${r.status} ${await r.text()}`);
  return r.status === 204 ? null : r.json().catch(() => null);
}

// Een effen PNG met een zachte verloop, zonder extra pakketten (demo-"foto's")
function png(w, h, [r1, g1, b1], [r2, g2, b2]) {
  const crcTable = Array.from({ length: 256 }, (_, n) => {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    return c >>> 0;
  });
  const crc = (buf) => {
    let c = 0xffffffff;
    for (const b of buf) c = crcTable[(c ^ b) & 0xff] ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  };
  const chunk = (type, data) => {
    const len = Buffer.alloc(4);
    len.writeUInt32BE(data.length);
    const td = Buffer.concat([Buffer.from(type), data]);
    const c = Buffer.alloc(4);
    c.writeUInt32BE(crc(td));
    return Buffer.concat([len, td, c]);
  };
  const raw = Buffer.alloc((w * 3 + 1) * h);
  for (let y = 0; y < h; y++) {
    raw[y * (w * 3 + 1)] = 0;
    for (let x = 0; x < w; x++) {
      const t = (x / w + y / h) / 2;
      const i = y * (w * 3 + 1) + 1 + x * 3;
      raw[i] = r1 + (r2 - r1) * t;
      raw[i + 1] = g1 + (g2 - g1) * t;
      raw[i + 2] = b1 + (b2 - b1) * t;
    }
  }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(w, 0);
  ihdr.writeUInt32BE(h, 4);
  ihdr.set([8, 2, 0, 0, 0], 8);
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", ihdr),
    chunk("IDAT", deflateSync(raw)),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

// Het beheerdersaccount (eerste bezoek) of inloggen
let tokens = await fetch(base + "/api/v1/auth/setup", {
  method: "POST",
  headers: { "content-type": "application/json" },
  body: JSON.stringify({ email: EMAIL, display_name: "Demo Admin", password: PASSWORD }),
}).then((r) => (r.ok ? r.json() : null));
tokens ??= await api("/api/v1/auth/login", { method: "POST", body: JSON.stringify({ email: EMAIL, password: PASSWORD }) });
const token = tokens.access_token;

// Demo-seed: verzonnen mappen en bestanden (alleen bij de eerste run; daarna staan ze er al)
async function folder(parent, name) {
  const made = await api(`/api/v1/files/${parent}/folders`, { method: "POST", body: JSON.stringify({ name }) }, token);
  if (made?.id) return made.id;
  const list = await api(`/api/v1/files/${parent}/children`, {}, token);
  return (list?.children ?? []).find((c) => c.name === name)?.id;
}
async function upload(parent, name, body, type = "application/octet-stream") {
  if (!parent) return;
  await fetch(`${base}/api/v1/files/${parent}/upload?name=${encodeURIComponent(name)}&conflict=fail`, {
    method: "PUT",
    headers: { authorization: `Bearer ${token}`, "content-type": type },
    body,
  });
}
const root = (await api("/api/v1/files/root", {}, token)).folder.id;
const docs = await folder(root, "Documents");
const photos = await folder(root, "Photos");
const projects = await folder(root, "Projects");
await folder(root, "Music");
await folder(root, "Shared with family");
const holiday = photos && (await folder(photos, "Holiday 2026"));
await upload(docs, "Welcome.md", "# Welcome\n\nThis is a demo installation with made-up data.\n", "text/markdown");
await upload(docs, "Shopping list.txt", "Bread\nCoffee\nApples\nOat milk\n", "text/plain");
await upload(docs, "Budget 2027.csv", "Month,Income,Expenses\nJanuary,3200,2650\nFebruary,3200,2410\nMarch,3350,2780\n", "text/csv");
await upload(projects, "Garden plan.md", "# Garden plan\n\n- Raised beds\n- Herbs by the kitchen\n- Rain barrel\n", "text/markdown");
const colours = [
  [[255, 183, 77], [229, 57, 53]],
  [[79, 195, 247], [26, 35, 126]],
  [[129, 199, 132], [27, 94, 32]],
  [[206, 147, 216], [74, 20, 140]],
  [[255, 241, 118], [245, 124, 0]],
  [[128, 222, 234], [0, 96, 100]],
];
for (const [i, [a, b]] of colours.entries()) {
  await upload(holiday ?? photos, `IMG_${String(2101 + i)}.png`, png(1200, 800, a, b), "image/png");
}

const browser = await chromium.launch();

// De vijf schermen bovenaan README.md: dashboard, bestanden, foto's, films en thuis, met de
// plugins die daarbij horen aan. Na de andere schermen, want die tonen een verse installatie.
async function readmeShots() {
  const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body ?? {}) }, token);
  for (const id of [
    "dashboard", "agenda", "taken", "thuis", "thuis-voertuigen", "thuis-planten", "thuis-inventaris",
    "thuis-onderhoud", "thuis-kosten", "thuis-recepten", "thuis-documenten", "thuis-verbruik",
  ]) {
    await post(`/api/v1/admin/plugins/${id}/enable`).catch((e) => console.error(`plugin ${id}: ${e.message}`));
  }

  // Tekeningen: een landschap of een affiche als SVG, door Chromium omgezet naar JPEG
  const canvas = await browser.newPage();
  let seed = 7;
  const rnd = (a, b) => a + ((seed = (seed * 16807) % 2147483647) / 2147483647) * (b - a);
  const draw = async (w, h, svg) => {
    await canvas.setViewportSize({ width: w, height: h });
    await canvas.setContent(
      `<style>*{margin:0}</style><svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}">${svg}</svg>`,
    );
    return canvas.screenshot({ type: "jpeg", quality: 88 });
  };
  const sky = (id, hue) =>
    `<linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop stop-color="hsl(${hue} 60% 50%)"/>` +
    `<stop offset="1" stop-color="hsl(${hue + 15} 70% 78%)"/></linearGradient>`;
  const landscape = (w, h) => {
    const hills = [0.5, 0.65, 0.8].map((top, i) => {
      const points = Array.from({ length: 11 }, (_, x) => `${(x * w) / 10},${h * (top + rnd(-0.07, 0.07))}`);
      return `<polygon fill="hsl(${rnd(95, 150)} 45% ${24 + i * 9}%)" points="0,${h} ${points.join(" ")} ${w},${h}"/>`;
    });
    const hue = [12, 25, 195, 210, 225, 250][Math.floor(rnd(0, 6))];
    return (
      `${sky("s", hue)}<rect width="${w}" height="${h}" fill="url(#s)"/>` +
      `<circle cx="${rnd(0.2, 0.8) * w}" cy="${rnd(0.14, 0.4) * h}" r="${h * 0.075}" fill="#ffedc8"/>${hills.join("")}`
    );
  };

  // Verzonnen films: een testbeeld van enkele seconden, elk in een eigen map met een affiche
  const films = await folder(root, "Films");
  const tmp = mkdtempSync(join(tmpdir(), "demo-film-"));
  try {
    for (const [i, title] of [
      "Ashes and Embers (2013)", "Clockwork Garden (1994)", "Copper Sky (2005)", "Glass Mountain (2015)",
      "Hidden Frequencies (2012)", "Midnight in the Orchard (1987)", "Rooftop Summer (2021)", "The False Port (2001)",
      "The Ninth Bridge (2010)", "The Paper Harbour (1999)", "Tide Tables (2018)", "Winter's Lantern (2016)",
    ].entries()) {
      const file = join(tmp, `${i}.mp4`);
      execFileSync("ffmpeg", [
        "-loglevel", "error", "-f", "lavfi", "-i", `color=c=0x${(0x203040 + i * 0x0b0703).toString(16)}:s=640x360:d=4`,
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", file,
      ]);
      const map = await folder(films, title);
      await upload(map, `${title}.mp4`, readFileSync(file), "video/mp4");
      const words = title.replace(/ \(\d+\)$/, "").toUpperCase().split(" ");
      const half = Math.ceil(words.length / 2);
      const line = (text, y) =>
        `<text x="300" y="${y}" text-anchor="middle" font-family="sans-serif" font-size="54" fill="#fff">${text}</text>`;
      const poster =
        `<linearGradient id="p" x1="0" y1="0" x2="0" y2="1"><stop stop-color="hsl(${i * 47} 50% 24%)"/>` +
        `<stop offset="1" stop-color="hsl(${i * 47 + 60} 55% 42%)"/></linearGradient><rect width="600" height="900" fill="url(#p)"/>` +
        `<circle cx="${rnd(180, 420)}" cy="300" r="150" fill="#ffedc8"/>` +
        line(words.slice(0, half).join(" "), 670) +
        line(words.slice(half).join(" "), 740);
      await upload(map, "poster.jpg", await draw(600, 900, poster), "image/jpeg");
    }
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
  // De foto's na de films: het nieuwste staat bovenaan
  for (let i = 0; i < 32; i++) {
    await upload(holiday ?? photos, `DSC_${3400 + i}.jpg`, await draw(1200, 1200, landscape(1200, 1200)), "image/jpeg");
  }
  await post("/api/v1/media/libraries", { name: "Films", kind: "movies", root_id: films });

  // Agenda, taken en thuis
  const now = new Date();
  const day = (n) => new Date(now.getTime() + n * 86_400_000).toISOString().slice(0, 10);
  const { calendars } = await api("/api/v1/agenda", { headers: { "accept-language": "en" } }, token);
  for (const [summary, hour] of [["Dentist", 9], ["Team stand-up", 11], ["Football training", 18], ["Dinner with friends", 20]]) {
    const at = (h) => `${day(0)}T${String(h).padStart(2, "0")}:00:00Z`;
    await post("/api/v1/agenda/events", { calendar_id: calendars[0].id, summary, start: at(hour), end: at(hour + 1) });
  }
  for (const title of ["Book summer holiday", "Pay the energy bill", "Water the garden"]) await post("/api/v1/taken/tasks", { title, due: day(0) });
  for (const [kind, titles] of Object.entries({
    voertuigen: ["Family car", "Cargo bike"],
    planten: ["Monstera", "Basil", "Lemon tree"],
    inventaris: ["Washing machine", "Television"],
    onderhoud: ["Boiler"],
    kosten: ["Internet"],
    recepten: ["Tomato soup"],
  })) {
    for (const title of titles) await post(`/api/v1/thuis/${kind}`, { title }).catch((e) => console.error(e.message));
  }
  for (const [title, days] of [["Water the plants", 2], ["Car inspection", 10], ["Replace smoke alarm battery", 21], ["Boiler service", 35]]) {
    await post("/api/v1/thuis/herinneringen", { title, due: day(days), lead_days: 3 });
  }

  // De affiches en miniaturen maakt de server op de achtergrond
  await canvas.waitForTimeout(30_000);
  await canvas.close();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2, locale: "en", colorScheme: "light" });
  await ctx.addInitScript(() => localStorage.setItem("platform-locale", "en"));
  const page = await ctx.newPage();
  await page.goto(base + "/login");
  await page.getByLabel(/e-?mail/i).fill(EMAIL);
  await page.getByLabel(/password/i).first().fill(PASSWORD);
  await page.keyboard.press("Enter");
  await page.waitForTimeout(2500);
  for (const [name, path] of [
    ["dashboard", "/dashboard"],
    ["files", "/"],
    ["photos", "/fotos"],
    ["films", "/media/films"],
    ["home", "/thuis"],
  ]) {
    await page.goto(base + path);
    await page.waitForTimeout(3000);
    await page.screenshot({ path: `${out}/${name}.png` });
  }
  await ctx.close();
}

if (video) {
  // Een korte rondleiding (±20 s): inloggen, bestanden, foto's, beheer, plugins, over & updates
  const ctx = await browser.newContext({
    viewport: { width: 1280, height: 800 },
    locale: "en",
    colorScheme: "light",
    recordVideo: { dir: out, size: { width: 1280, height: 800 } },
  });
  await ctx.addInitScript(() => localStorage.setItem("platform-locale", "en"));
  const page = await ctx.newPage();
  await page.goto(base + "/login");
  await page.waitForTimeout(800);
  await page.getByLabel(/e-?mail/i).pressSequentially(EMAIL, { delay: 25 });
  await page.getByLabel(/password/i).first().pressSequentially(PASSWORD, { delay: 25 });
  await page.keyboard.press("Enter");
  await page.waitForTimeout(1500);
  for (const id of [root, photos, holiday].filter(Boolean)) {
    await page.goto(id === root ? base + "/" : `${base}/map/${id}`);
    await page.waitForTimeout(2000);
  }
  for (const path of ["/beheer", "/beheer/plugins", "/beheer/over-updates"]) {
    await page.goto(base + path);
    await page.waitForTimeout(2500);
  }
  await page.mouse.wheel(0, 400);
  await page.waitForTimeout(1500);
  await ctx.close();
  await browser.close();
  console.log("opname:", out);
  process.exit(0);
}

for (const locale of ["en", "nl"]) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2, locale, colorScheme: "light" });
  await ctx.addInitScript(([l]) => localStorage.setItem("platform-locale", l), [locale]);
  const page = await ctx.newPage();
  await page.goto(base + "/login");
  await page.getByLabel(/e-?mail/i).waitFor();
  await page.waitForTimeout(500);
  await page.screenshot({ path: `${out}/login-${locale}.png` });
  await page.getByLabel(/e-?mail/i).fill(EMAIL);
  await page.getByLabel(/wachtwoord|password/i).first().fill(PASSWORD);
  await page.keyboard.press("Enter");
  await page.waitForTimeout(2500);
  for (const [name, path] of [
    ["files", "/"],
    ["admin", "/beheer"],
    ["plugins", "/beheer/plugins"],
    ["updates", "/beheer/over-updates"],
  ]) {
    await page.goto(base + path);
    await page.waitForTimeout(2000);
    await page.screenshot({ path: `${out}/${name}-${locale}.png` });
  }
  // De fotomap als raster
  if (holiday) {
    await page.goto(`${base}/map/${holiday}`);
    await page.waitForTimeout(2500);
    await page.screenshot({ path: `${out}/photos-${locale}.png` });
  }
  await ctx.close();
}
await readmeShots();
await browser.close();
console.log("klaar:", out);
