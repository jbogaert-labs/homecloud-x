// Telefoon koppelen (plugin telefoon): de afstandsbediening moet de knoppen kunnen gebruiken die
// de videospeler en de muziekspeler bij de Media Session zetten (vorige, volgende, zoeken). De
// browser geeft die niet terug, dus onthouden we ze hier: player/mediasession.ts en music/player.ts
// roepen dit aan zodra ze laden, dus vóór een speler iets zet (niet meer in main.tsx: zo zit het
// niet in de eerste lading). Klein gehouden; de rest staat in remote.ts.

type Action = MediaSessionAction;

const handlers = new Map<Action, MediaSessionActionHandler>();
let position: { duration: number; position: number; playbackRate: number; at: number } | null = null;
let installed = false;

export function installMediaHook(): void {
  const ms = typeof navigator === "undefined" ? undefined : navigator.mediaSession;
  if (installed || !ms || typeof ms.setActionHandler !== "function") return;
  installed = true;
  try {
    const set = ms.setActionHandler.bind(ms);
    ms.setActionHandler = (action: Action, handler: MediaSessionActionHandler | null) => {
      if (handler) handlers.set(action, handler);
      else handlers.delete(action);
      set(action, handler);
    };
    if (typeof ms.setPositionState === "function") {
      const setPos = ms.setPositionState.bind(ms);
      ms.setPositionState = (s?: MediaPositionState) => {
        position =
          s && typeof s.duration === "number" && typeof s.position === "number"
            ? { duration: s.duration, position: s.position, playbackRate: s.playbackRate ?? 1, at: Date.now() }
            : null;
        setPos(s);
      };
    }
  } catch {
    // Een browser die het object niet laat aanpassen: de afstandsbediening valt terug op het element
  }
}

/** De knop die een speler zette, of undefined. */
export function mediaHandler(action: Action): MediaSessionActionHandler | undefined {
  return handlers.get(action);
}

/** De laatst gemelde positie, met het moment (Date.now()) waarop. */
export function mediaPosition(): typeof position {
  return position;
}
