import type { Translation } from "../types";
import type nl from "./muziekherkenning.nl";

const en: Translation<typeof nl> = {
  label: "Recognize",
  setup: {
    title: "No key set up yet",
    text: "An admin adds a free key from AudD (microphone) or AcoustID (files) under Admin → Plugins → Music recognition.",
    link: "To Plugins",
  },
  listen: {
    title: "What song is this?",
    start: "Listen",
    stop: "Stop and recognize",
    listening: "Listening… {n} s left",
    file: "Choose a file",
    busy: "Recognizing…",
    hint: "Hold your device close to the music. A recording takes at most {n} seconds.",
    weakMic:
      "Without an AudD token the microphone recognizes poorly: AcoustID is made for whole files.",
    noMic:
      "No access to the microphone. Choose a file, or allow the microphone in your browser.",
    unsupported: "This browser cannot record. Choose a file.",
    none: "Nothing found. Try a longer or louder fragment.",
  },
  match: {
    label: "Found",
    score: "{n}% sure",
    play: "Play",
    inLibrary: "In your library",
    youtube: "Search on YouTube",
    discover: "Discover the artist",
    open: "Open at AudD",
    via: { audd: "Recognized by AudD", acoustid: "Recognized by AcoustID" },
  },
  history: {
    title: "Recognized before",
    empty: "What you recognize shows up here.",
    clear: "Clear all",
    remove: "Remove",
    cleared: "History cleared",
  },
  discover: {
    title: "Discover",
    search: "Search an artist",
    searchButton: "Search",
    noHits: "No artist found.",
    back: "Back",
    radio: "Radio from your library",
    radioEmpty: "Nothing by this artist or similar artists is in your library.",
    radioStarted: { one: "Radio: {n} track", other: "Radio: {n} tracks" },
    inLibrary: "To the artist in your library",
    similar: "Similar artists",
    noSimilar: "ListenBrainz knows no similar artists.",
    top: "Most popular tracks",
    noTop:
      "With a ListenBrainz token (Admin → Plugins) you see the most popular tracks here.",
    listens: { one: "{n} listen", other: "{n} listens" },
  },
};

export default en;
