// Foutcodes van Muziek → Herkennen (api/app/routers/muziekherkenning.py)
export default {
  herkenning_uit: {
    en: "Set up a key first (Admin → Plugins → Music recognition)",
  },
  herkenning_bron: { en: "The recognition service is not answering right now" },
  herkenning_sleutel: {
    en: "The key of this service does not work (or the free recognitions are used up)",
  },
  herkenning_te_snel: { en: "A few too many requests; try again shortly" },
  herkenning_onleesbaar: { en: "No usable audio in this (or too short)" },
} satisfies Record<string, { en: string }>;
