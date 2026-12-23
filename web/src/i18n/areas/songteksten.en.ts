import type { Translation } from "../types";
import type nl from "./songteksten.nl";

const en: Translation<typeof nl> = {
  label: "Lyrics",
  loading: "Fetching lyrics…",
  none: "No lyrics for this track.",
  hint: "Put an .lrc file with the same name next to the track (for example 01 - Title.lrc), or lyrics in the file's tags.",
  unsynced: "Not timed: these lyrics don't scroll along.",
};

export default en;
