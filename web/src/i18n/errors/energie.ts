// Error codes of Energy (plugin energie; app/routers/energie.py, app/energie/ha.py). The Dutch
// text comes from the server, this is the English one.
export default {
  energie_geen_ha: { en: "Enter the address and token of Home Assistant first (Admin → Plugins → Energy)" },
  energie_onbereikbaar: { en: "Home Assistant cannot be reached" },
  energie_token: { en: "Home Assistant refuses the token" },
  energie_ha_fout: { en: "Home Assistant gave an answer that cannot be used" },
  energie_rol: { en: "Unknown part" },
  energie_sensor: { en: "This is not a sensor of Home Assistant" },
} satisfies Record<string, { en: string }>;
