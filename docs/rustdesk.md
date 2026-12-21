# Remote: RustDesk (plugin `rustdesk`)

Request from Jonas (6-12): a RustDesk tab for remote control through the web client. Same
approach as Gaming (Jonas' choice 7-12): the heavy work in separate containers, the platform
shows the tab.

## Structure

- **RustDesk server** (`infra/rustdesk/compose.yaml`): `hbbs` (ID, TCP/UDP 21116, NAT test 21115)
  and `hbbr` (relay, TCP 21117) from [rustdesk-server](https://github.com/rustdesk/rustdesk-server)
  (OSS, AGPL-3.0), pinned version 1.1.16, host network. The key is in `data/id_ed25519.pub`.
- **Platform**: plugin `rustdesk` (off by default, category integration) with the options ID
  server, key and (optionally) the address of a web client. `GET /api/v1/rustdesk` returns the
  settings for devices and whether hbbs accepts a TCP connection on 21116 (remembered for 30 s).
  Tab **Remote** (`/op-afstand`, not for guests): status, ID server/relay/key with copy buttons,
  button **Open web client** (own window) and a link to the downloads.

## RustDesk in the browser (Jonas 7-12)

RustDesk's official web client with your own server is part of the paid Pro version, and a WASM
build cannot do plain TCP/UDP. So: the free RustDesk desktop client in a container with a virtual
screen (`infra/rustdesk-web`, image `lscr.io/linuxserver/rustdesk`, pinned tag), shown in the
browser. On every start `init/50-rustdesk-server.sh` points the client at your own ID server,
relay and key (RustDesk2.toml), so there is nothing to set in the client itself.

- Ports: TCP 3000 (http) and 3001 (https, self-signed), LAN only.
- Sign-in on the page: `WEB_USER`/`WEB_PASSWORD` (the container's basic auth). The platform passes
  no token; the button opens the address in its own window (fixed CSP, no iframe).
- In Admin → Plugins → RustDesk: *Address of RustDesk in the browser* = `https://<machine>:3001`.
  The Remote tab then shows the button **RustDesk in the browser**.
- A bit slower than the app (the picture crosses the network twice), but completely free.
- ClusterForge (role in the package "Remote & Gaming"): image and tag from `.env.example`, env
  `WEB_PASSWORD` (secret), `RUSTDESK_ID_SERVER`, `RUSTDESK_RELAY`, `RUSTDESK_KEY`, keep volume
  `/config`, `shm_size` 1 GB, script `init/` as a root-owned file on `/custom-cont-init.d`.

## Outside the home

Forward TCP 21115-21117 and UDP 21116 to the machine with the RustDesk server, or use it only in
the LAN. ClusterForge: nothing needed unless the containers run through CF.
