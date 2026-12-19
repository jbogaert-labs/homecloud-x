// Muziek zoals Plexamp (19-12): de ingang naar src/musicplus (sterren, radio, geluid). Dat laadt
// lazy met zijn eigen gebied, zodat het budget van muziek niet groeit; dit bestand is klein.

import { type ComponentProps, type ComponentType, type JSX, Suspense } from "react";
import { lazyWithAreas } from "../i18n";
import type { MenuItem } from "../ui/Menu";

/** Wat src/musicplus invult zodra het geladen is: de extra regels in het menu van een nummer. */
export const plusSlot: { trackMenu?: (nodeId: string) => MenuItem[] } = {};

const load = () => import("../musicplus/Plus");

function part<K extends "StarsButton" | "RadioButton" | "RowStars" | "LoadTrackRatings" | "SoundMenu">(name: K) {
  type P = ComponentProps<Awaited<ReturnType<typeof load>>[K]>;
  const Lazy = lazyWithAreas<P>(
    () => load().then((m) => ({ default: m[name] as unknown as ComponentType<P> })),
    ["musicplus"],
  );
  return function Part(props: P): JSX.Element {
    return (
      <Suspense fallback={null}>
        <Lazy {...(props as P & JSX.IntrinsicAttributes)} />
      </Suspense>
    );
  };
}

export const StarsButton = part("StarsButton");
export const RadioButton = part("RadioButton");
export const RowStars = part("RowStars");
export const LoadTrackRatings = part("LoadTrackRatings");
export const SoundMenu = part("SoundMenu");
