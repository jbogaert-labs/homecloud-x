// Muziek zoals Plexamp (19-12, src/musicplus): sterren, radio en geluid. Een eigen gebied
// zodat het lazy laadt (het budget van muziek).
import type { Translation } from "../types";
import type nl from "./musicplus.nl";

const en: Translation<typeof nl> = {
  rate: "Rate",
  rateNow: "Rate ({stars})",
  unrate: "Remove rating",
  rated: { one: "Rated {n} star", other: "Rated {n} stars" },
  unrated: "Rating removed",
  rateLabel: "Rating for {name}: {stars}",
  none: "none",
  trackRadio: "Radio from this track",
  artistRadio: "Artist radio",
  libraryRadio: "Library radio",
  favoritesRadio: "My favourites",
  radioEmpty: "Nothing for this radio yet. Rate tracks 4 or 5 stars for your favourites.",
  sound: "Sound",
  normalize: "Normalise volume",
  fade: "Transition between tracks",
  fadeOff: "None",
  fadeSeconds: "{n} seconds",
};

export default en;
