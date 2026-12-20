# Notifications to the central ntfy (plugin `ntfy-media`)

Following the guide "ntfy integration for all projects" (8/12/2026). The ntfy server runs
centrally on ClusterForge's Mailrelay cluster (VIP `http://192.168.0.109`, for the phone
`https://ntfy.example.com`). The platform sends to topic **`media`** with a token of its own (user
`app-media`) that may only write.

## Setting it up

- **ClusterForge** sets `NTFY_URL`, `NTFY_TOKEN` and `NTFY_TOPIC` in the platform's environment
  (single node: in `/opt/platform/.env`, `infra/single/compose.yaml` passes them on). Empty = off.
- Or in **Admin → Plugins → Notifications to ntfy (admin) → Settings**: server, token (hidden),
  topic, minimum priority, address of the platform. What is set there wins over the environment.
  Never put the token in chat, git or logs.
- Block **Test notification and status**: where it goes, whether there is a token (never the
  token itself), and the button **Send test notification**.
- Network: outbound TCP 80 to 192.168.0.109 (ntfy).

## What is reported

| Notification | Priority | Resolved |
|---|---|---|
| Data disk almost full (per node) | high (4) | |
| Backup failed | high (4) | "succeeded again" (3), only after a failure |
| Insights threshold (e.g. SeaweedFS, disk, CPU) | high (4) | "back to normal" (3), only if it fired before |
| Virus found (without file name) | high (4) | |
| Damaged files in media (without names; `docs/media-beschadigd.md`) | high (4) | "none left" (3), only after a notification |
| Platform updated (new commit) | default (3) | |

- Never personal notifications (sharing, comments, conversations, new sign-in, a user's
  storage): those stay in the bell and the plugin "Notifications on your phone".
- De-duplication: the same problem at most once an hour. The "fired" state is in the database
  (setting `ntfy_media`), so a command (backup) also knows about "resolved".
- Every notification has a Click link to the right page (with the platform's address).
- ntfy down or no token: the platform just keeps working (timeout 5 s). What did not arrive waits
  in a small queue (20) and is retried every minute.

Code: `api/app/ntfy_media.py`, `api/app/routers/ntfy_media.py`,
`web/src/admin/NtfyMediaPanel.tsx`. The hook is `notification_added` (app/notify.py).
