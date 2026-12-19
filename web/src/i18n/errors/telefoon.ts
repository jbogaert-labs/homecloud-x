// Foutcodes van Telefoon koppelen (plugin telefoon; app/routers/telefoon.py). De Nederlandse
// tekst komt van de server, dit is de Engelse.
export default {
  telefoon_token: { en: "This phone is no longer linked" },
  telefoon_offline: { en: "The phone is not connected right now. Open the app or check that Phone link is on." },
  telefoon_off: { en: "This phone has been unlinked" },
  telefoon_bad_name: { en: "Give the phone a name" },
  telefoon_bad_url: { en: "Only an http or https address" },
  telefoon_invalid: { en: "This cannot be sent to the phone" },
  telefoon_player_gone: { en: "This player is no longer there" },
} satisfies Record<string, { en: string }>;
