// Muziek zoals Plexamp (19-12): de knoppen en menu's van sterren, radio en geluid. Lazy (eigen
// chunk en eigen gebied musicplus), zodat het budget van muziek niet groeit; src/music/plus.tsx
// laadt dit en de lijst van nummers vraagt via plusSlot om de extra regels in het menu.

import { type JSX, useEffect, useState, useSyncExternalStore } from "react";
import { t } from "../i18n";
import { plusSlot } from "../music/plus";
import { player } from "../music/player";
import { FADES, saveFade, saveNormalize } from "./sound";
import { Icon } from "../ui/Icon";
import { MenuButton, type MenuItem } from "../ui/Menu";
import {
  loadRatings,
  playRadio,
  type RadioMode,
  rate,
  type RatingKind,
  ratingsVersion,
  starsOf,
  starText,
  subscribeRatings,
} from "./ratings";

/** Opnieuw tekenen als er sterren bijkomen of veranderen. */
function useRatings(): number {
  return useSyncExternalStore(subscribeRatings, ratingsVersion, ratingsVersion);
}

/** Het submenu "Beoordelen": 5 tot 1 ster, en weghalen. */
function rateMenu(kind: RatingKind, target: string): MenuItem {
  const now = starsOf(kind, target);
  return {
    id: "rate",
    label: now ? t("musicplus.rateNow", { stars: starText(now) }) : t("musicplus.rate"),
    icon: "star",
    items: [
      ...[5, 4, 3, 2, 1].map((n) => ({
        id: `rate-${n}`,
        label: starText(n),
        checked: now === n,
        radio: true,
        onSelect: () => void rate(kind, target, n),
      })),
      { id: "rate-0", label: t("musicplus.unrate"), disabled: now === 0, onSelect: () => void rate(kind, target, 0) },
    ],
  };
}

// De extra regels in het menu van een nummer (radio vanaf hier, beoordelen)
plusSlot.trackMenu = (nodeId) => [
  {
    id: "radio",
    label: t("musicplus.trackRadio"),
    icon: "sync",
    separatorBefore: true,
    onSelect: () => void playRadio("track", nodeId),
  },
  rateMenu("track", nodeId),
];

/** De sterren van een album of artiest bovenaan de pagina, als knop met het menu. */
export function StarsButton({ kind, target, label }: { kind: RatingKind; target: string; label: string }): JSX.Element {
  useRatings();
  useEffect(() => {
    void loadRatings(kind, [target]);
  }, [kind, target]);
  const now = starsOf(kind, target);
  const text = t("musicplus.rateLabel", { name: label, stars: now ? starText(now) : t("musicplus.none") });
  return (
    <MenuButton items={() => rateMenu(kind, target).items ?? []} label={text} className="btn music-stars">
      <span aria-hidden="true">{starText(now)}</span>
      <span className="sr-only">{text}</span>
    </MenuButton>
  );
}

const RADIO_LABEL = {
  artist: "musicplus.artistRadio",
  track: "musicplus.trackRadio",
  library: "musicplus.libraryRadio",
  favorites: "musicplus.favoritesRadio",
} as const;

/** Een radio-knop: ophalen en spelen. */
export function RadioButton({ mode, seed }: { mode: RadioMode; seed?: string }): JSX.Element {
  const [busy, setBusy] = useState(false);
  return (
    <button
      type="button"
      className="btn"
      aria-busy={busy || undefined}
      onClick={() => {
        if (busy) return;
        setBusy(true);
        void playRadio(mode, seed).finally(() => setBusy(false));
      }}
      data-radio={mode}
    >
      <Icon name="sync" size={16} />
      {t(RADIO_LABEL[mode])}
    </button>
  );
}

/** De sterren in een regel van de lijst (niets zonder sterren). */
export function RowStars({ nodeId }: { nodeId: string }): JSX.Element | null {
  useRatings();
  const n = starsOf("track", nodeId);
  return n > 0 ? <span className="music-track-stars">{starText(n)} </span> : null;
}

/** Haalt de sterren van een hele lijst in één vraag op (tekent niets). */
export function LoadTrackRatings({ ids }: { ids: string }): null {
  useEffect(() => {
    if (ids) void loadRatings("track", ids.split(","));
  }, [ids]);
  return null;
}

/** Geluid in de muziekbalk: volume gelijktrekken en een zachte overgang. */
export function SoundMenu(): JSX.Element {
  const state = useSyncExternalStore(player.subscribe, player.snapshot, player.snapshot);
  useEffect(() => {
    void player.loadSound();
  }, []);
  return (
    <MenuButton
      icon="settings"
      label={t("musicplus.sound")}
      items={() => [
        {
          id: "normalize",
          label: t("musicplus.normalize"),
          checked: state.normalize,
          onSelect: () => {
            saveNormalize(!state.normalize);
            player.setSound({ normalize: !state.normalize, fade: state.fade });
          },
        },
        {
          id: "fade",
          label: t("musicplus.fade"),
          separatorBefore: true,
          items: FADES.map((s) => ({
            id: `fade-${s}`,
            label: s ? t("musicplus.fadeSeconds", { n: s }) : t("musicplus.fadeOff"),
            checked: state.fade === s,
            radio: true,
            onSelect: () => {
              saveFade(s);
              player.setSound({ normalize: state.normalize, fade: s });
            },
          })),
        },
      ]}
    />
  );
}
