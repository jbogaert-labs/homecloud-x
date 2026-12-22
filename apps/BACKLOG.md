# Backlog: client apps (Android, desktop, webOS)

Open work for the client apps. Every item becomes one PR to `main` with green CI. Finished work
is in `apps/CHANGELOG.md`; the old per-branch list of the private development repo stays in the
archive repo.

## Open

1. **Android: smaller and faster release** (performance, postponed). R8 for the release build
   (`isMinifyEnabled` is still `false`). Only makes sense with a release key in the secrets; it
   cannot be checked without a build and a device.

## For the maintainer

- Add the signing secrets in this repo (`ANDROID_KEYSTORE_B64`, `ANDROID_KEYSTORE_PASSWORD`,
  `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`, `TAURI_SIGNING_PRIVATE_KEY`,
  `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`, variable `PLATFORM_UPDATE_PUBKEY`). Until then the apps
  keep coming from the `clients` release of the archive repo.
