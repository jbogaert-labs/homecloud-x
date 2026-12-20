// Foutcodes van Games (plugin games; app/media/errors.py games_off) buiten de codes van §3.4.
export default {
  media_games_off: { en: "Turn on the Games plugin first" },
  // In-browser emulator (app/routers/emulators.py)
  emulator_no_game: { en: "This game cannot run in the emulator" },
  emulator_no_save: { en: "No save yet" },
  emulator_no_save_place: { en: "No place to keep saves" },
  emulator_missing: { en: "EmulatorJS is not installed" },
} satisfies Record<string, { en: string }>;
