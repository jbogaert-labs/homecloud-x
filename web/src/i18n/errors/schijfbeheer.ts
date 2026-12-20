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
  // Phase B: changes (app/schijfbeheer/changes.py)
  schijfbeheer_writes_off: {
    en: `Changes are off: turn on "Allow changes" for the Disk management plugin`,
  },
  schijfbeheer_node_offline: { en: "Node {node} is offline" },
  schijfbeheer_ct_not_found: { en: "CT {vmid} is not on this node" },
  schijfbeheer_path: { en: "Give an absolute path in the CT, e.g. /mnt/data" },
  schijfbeheer_path_reserved: { en: "This path belongs to the system in the CT" },
  schijfbeheer_path_used: { en: "There already is a mount point on this path" },
  schijfbeheer_storage: {
    en: "Choose an active storage that may hold container disks (content rootdir)",
  },
  schijfbeheer_size: { en: "Give a size in GiB (at least 1)" },
  schijfbeheer_no_space: { en: "There is not enough free space on this storage" },
  schijfbeheer_no_slot: { en: "This CT already has 256 mount points" },
  schijfbeheer_bind: { en: "A host folder does not grow through Proxmox" },
  schijfbeheer_pool_name: { en: "A pool name starts with a letter (a-z, 0-9, _ . : -)" },
  schijfbeheer_pool_exists: { en: "There already is a pool or storage with that name" },
  schijfbeheer_raid: { en: "Choose single, mirror, raid10, raidz, raidz2 or raidz3" },
  schijfbeheer_ashift: { en: "ashift is between 9 and 16 (12 for most disks)" },
  schijfbeheer_compression: { en: "Choose lz4, zstd, on, off or gzip" },
  schijfbeheer_devices: { en: "Choose every disk once" },
  schijfbeheer_disk_in_use: { en: "Disk {disk} is in use ({used}): only empty disks" },
  schijfbeheer_raid_disks: { en: "{raidlevel} needs at least {count} disks (raid10: an even number)" },
  schijfbeheer_plan_invalid: { en: "This plan is not valid: make a new one" },
  schijfbeheer_plan_expired: { en: "This plan has expired: make a new one" },
  schijfbeheer_plan_changed: {
    en: "Something changed on the host since the plan: look at it again",
  },
  schijfbeheer_task_failed: { en: "Proxmox reports an error: {detail}" },
  schijfbeheer_confirm: { en: "The confirmation does not match: type exactly what is asked" },
  schijfbeheer_password: { en: "Your password is not correct" },
} satisfies Record<string, { en: string }>;
