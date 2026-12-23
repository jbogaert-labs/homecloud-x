// Fouten uit de browser naar Beheer → Crashreporter (POST /api/v1/crashreporter/client, de eigenaar
// 19/12). Onverwerkte fouten en promises; React 19 meldt een crash bij het tekenen ook als "error".
// Geladen met het belletje (notify/Bell.tsx), een lazy chunk voor elke ingelogde gebruiker: zo komt
// er niets bij in de eerste lading. Hoogstens MAX meldingen per pagina, dezelfde fout één keer, en
// alleen het pad van de pagina (geen query). Staat het uit op de server, dan antwoordt hij 204 en
// bewaart hij niets.

import { api } from "../api";

const PATH = "/api/v1/crashreporter/client";
const MAX = 10;
const seen = new Set<string>();
let sent = 0;
let installed = false;

export interface ClientCrash {
  message: string;
  stack: string;
  url: string;
  source: string;
  user_agent: string;
}

/** Wat er naar de server gaat, of null als het geen echte fout is (een afgebroken fetch, een
 * script van een andere oorsprong zonder details). */
export function describe(reason: unknown, source: string, where: string): ClientCrash | null {
  let message = "";
  let stack = "";
  if (reason instanceof Error) {
    if (reason.name === "AbortError") return null;
    message = `${reason.name}: ${reason.message}`;
    stack = reason.stack ?? "";
  } else if (typeof reason === "string") {
    message = reason;
  } else if (reason !== undefined && reason !== null) {
    try {
      message = JSON.stringify(reason).slice(0, 500);
    } catch {
      message = String(reason);
    }
  }
  if (!message || message === "Script error.") return null;
  return {
    message: message.slice(0, 2000),
    stack: stack.slice(0, 20000),
    url: where.split(/[?#]/)[0].slice(0, 500),
    source,
    user_agent: navigator.userAgent.slice(0, 500),
  };
}

function send(crash: ClientCrash | null): void {
  if (!crash || sent >= MAX || !api.loggedIn) return;
  const key = `${crash.message}|${crash.stack.split("\n")[1] ?? ""}`;
  if (seen.has(key)) return;
  seen.add(key);
  sent++;
  api.request("POST", PATH, crash).catch(() => {
    /* niet te melden: dan niet */
  });
}

export function install(): void {
  if (installed || typeof window === "undefined") return;
  installed = true;
  window.addEventListener("error", (e) => {
    const where = e.filename ? `${e.filename}:${e.lineno}:${e.colno}` : "";
    send(describe(e.error ?? e.message, where ? `window.onerror ${where.split("/").pop()}` : "window.onerror", location.href));
  });
  window.addEventListener("unhandledrejection", (e) => {
    send(describe(e.reason, "unhandledrejection", location.href));
  });
}
