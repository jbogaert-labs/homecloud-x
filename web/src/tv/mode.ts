// TV mode on or off (phase 11, step 9; see tv.ts). This small part is in the first load: at start
// it decides whether this device is in TV mode. The remote-control keys (tv.ts and spatial.ts)
// load only then, as their own chunk: a device that is not a TV never fetches them.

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
    /* no storage: only for this time */
  }
}

let active = false;

export function isTv(): boolean {
  return active;
}

/** At app start: TV mode on if this device remembers it or the TV app asks for it. */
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
