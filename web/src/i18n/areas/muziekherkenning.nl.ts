// Muziek → Herkennen (plugin muziekherkenning, api/app/routers/muziekherkenning.py)
export default {
  label: "Herkennen",
  setup: {
    title: "Nog geen sleutel ingesteld",
    text: "Een beheerder zet bij Beheer → Plugins → Muziekherkenning een gratis sleutel van AudD (microfoon) of AcoustID (bestanden).",
    link: "Naar Plugins",
  },
  listen: {
    title: "Welk nummer is dit?",
    start: "Luisteren",
    stop: "Stoppen en herkennen",
    listening: "Luisteren… nog {n} s",
    file: "Kies een bestand",
    busy: "Herkennen…",
    hint: "Houd je toestel dicht bij de muziek. Een opname duurt hooguit {n} seconden.",
    weakMic:
      "Zonder token van AudD herkent de microfoon slecht: AcoustID is gemaakt voor volledige bestanden.",
    noMic:
      "Geen toegang tot de microfoon. Kies een bestand, of sta de microfoon toe in je browser.",
    unsupported: "Deze browser kan niet opnemen. Kies een bestand.",
    none: "Niets gevonden. Probeer het met een langer of luider fragment.",
  },
  match: {
    label: "Gevonden",
    score: "{n}% zeker",
    play: "Afspelen",
    inLibrary: "In je bibliotheek",
    youtube: "Zoek op YouTube",
    discover: "Ontdek de artiest",
    open: "Openen bij AudD",
    via: { audd: "Herkend door AudD", acoustid: "Herkend door AcoustID" },
  },
  history: {
    title: "Eerder herkend",
    empty: "Wat je herkent, komt hier.",
    clear: "Alles wissen",
    remove: "Weghalen",
    cleared: "Geschiedenis gewist",
  },
  discover: {
    title: "Ontdekken",
    search: "Zoek een artiest",
    searchButton: "Zoeken",
    noHits: "Geen artiest gevonden.",
    back: "Terug",
    radio: "Radio uit je bibliotheek",
    radioEmpty:
      "Van deze artiest en gelijkaardige artiesten staat niets in je bibliotheek.",
    radioStarted: { one: "Radio: {n} nummer", other: "Radio: {n} nummers" },
    inLibrary: "Naar de artiest in je bibliotheek",
    similar: "Gelijkaardige artiesten",
    noSimilar: "ListenBrainz kent geen gelijkaardige artiesten.",
    top: "Populairste nummers",
    noTop:
      "Met een token van ListenBrainz (Beheer → Plugins) zie je hier de populairste nummers.",
    listens: { one: "{n} luisterbeurt", other: "{n} luisterbeurten" },
  },
};
