// De tv-stand aan of uit (fase 11, stap 9; zie tv.ts). Dit kleine deel zit in de eerste lading:
// het beslist bij de start of dit toestel de tv-stand heeft. De toetsen van de afstandsbediening
// (tv.ts en spatial.ts) laden pas dan, als eigen chunk: wie geen tv is, haalt ze nooit op.

import "./tv.css";

const KEY = "tv.v1";

function stored(): boolean {
  try {
    return localStorage.getItem(KEY) !== null;
  } catch {
    return false;
  }
}

function store(on: boolean, app = "webos"): void {
  try {
    if (on) localStorage.setItem(KEY, app);
    else localStorage.removeItem(KEY);
  } catch {
    /* geen opslag: alleen voor deze keer */
  }
}

let active = false;

export function isTv(): boolean {
  return active;
}

/** Bij de start van de app: de tv-stand aan als dit toestel hem onthoudt of de tv-app hem vraagt. */
export function initTv(): void {
  if (typeof window === "undefined") return;
  const params = new URLSearchParams(location.search);
  if (location.pathname === "/tv" && params.has("uit")) {
    store(false);
    return;
  }
  const app = params.get("app");
  if (app === "webos" || app === "tizen") store(true, app);
  else if (location.pathname === "/tv") store(true);
  if (!stored()) return;
  active = true;
  document.documentElement.classList.add("tv");
  void import("./tv").then((m) => m.startTv());
}
