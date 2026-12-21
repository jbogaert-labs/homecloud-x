// Error codes of disk management (plugin schijfbeheer; app/schijfbeheer/proxmox.py,
// app/routers/schijfbeheer.py). The server sends the Dutch text; this is the English one.
export default {
  schijfbeheer_not_configured: {
    en: "Fill in the Proxmox address, the token ID and the token secret first (Admin → Plugins → Disk management)",
  },
  schijfbeheer_url: { en: "Give the Proxmox address with https, e.g. https://192.168.1.10:8006" },
  schijfbeheer_token_id: { en: "The token ID looks like user@realm!name, e.g. media@pve!schijfbeheer" },
  schijfbeheer_fingerprint_format: {
    en: "Give the SHA-256 fingerprint as Proxmox shows it (64 characters, e.g. AB:CD:…)",
  },
  schijfbeheer_fingerprint: {
    en: "Proxmox shows a different certificate than the configured fingerprint (renewed certificate, or a different device?)",
  },
  schijfbeheer_tls: {
    en: "The Proxmox certificate cannot be verified: fill in the fingerprint (Admin → Plugins → Disk management)",
  },
  schijfbeheer_unreachable: { en: "Proxmox cannot be reached" },
  schijfbeheer_auth: { en: "Proxmox refuses the token ID or the token secret" },
  schijfbeheer_forbidden: { en: "The token may not do this: give the privilege {privilege} on {path}" },
  schijfbeheer_forbidden_any: { en: "The token may not do this: give it the role from the guide" },
  schijfbeheer_status: { en: "Proxmox returned error {status_code}" },
  schijfbeheer_bad_response: { en: "Proxmox gave an unexpected answer" },
  schijfbeheer_not_found: { en: "Unknown node, pool or disk" },
} satisfies Record<string, { en: string }>;
