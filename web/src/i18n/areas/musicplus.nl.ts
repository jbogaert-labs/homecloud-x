// Muziek zoals Plexamp (19-12, src/musicplus): sterren, radio en geluid. Een eigen gebied
// zodat het lazy laadt (het budget van muziek).
export default {
  rate: "Beoordelen",
  rateNow: "Beoordelen ({stars})",
  unrate: "Sterren weghalen",
  rated: { one: "{n} ster gegeven", other: "{n} sterren gegeven" },
  unrated: "Sterren weggehaald",
  rateLabel: "Sterren voor {name}: {stars}",
  none: "geen",
  trackRadio: "Radio vanaf dit nummer",
  artistRadio: "Artiestradio",
  libraryRadio: "Bibliotheekradio",
  favoritesRadio: "Mijn favorieten",
  radioEmpty: "Nog niets voor deze radio. Geef nummers 4 of 5 sterren voor je favorieten.",
  sound: "Geluid",
  normalize: "Volume gelijktrekken",
  fade: "Overgang tussen nummers",
  fadeOff: "Geen",
  fadeSeconds: "{n} seconden",
} as const;
