// Telefoon koppelen: wat deze browser doet (localStorage, per browser) en het id van dit tabblad.
import { useSyncExternalStore } from "react";

export type Pref = "toasts" | "player";

const KEY: Record<Pref, string> = { toasts: "telefoon.toasts", player: "telefoon.player" };
const listeners = new Set<() => void>();

/** Aan, tenzij uitgezet in deze browser. */
export function prefOn(pref: Pref): boolean {
  try {
    return localStorage.getItem(KEY[pref]) !== "off";
  } catch {
    return true;
  }
}

export function setPref(pref: Pref, on: boolean): void {
  try {
    if (on) localStorage.removeItem(KEY[pref]);
    else localStorage.setItem(KEY[pref], "off");
  } catch {
    // geen opslag: dan blijft het aan
  }
  for (const l of [...listeners]) l();
}

export function usePref(pref: Pref): boolean {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    () => prefOn(pref),
    () => true,
  );
}

/** Een id voor dit tabblad, nieuw bij elke start (een gekopieerd tabblad deelt sessionStorage). */
function newSid(): string {
  const bytes = new Uint8Array(12);
  crypto.getRandomValues(bytes);
  return `tab${[...bytes].map((b) => b.toString(16).padStart(2, "0")).join("")}`;
}

export const TAB_SID = newSid();
