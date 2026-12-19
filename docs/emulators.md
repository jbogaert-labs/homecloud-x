# Emulators

The **Emulators** plugin plays your own ROMs from a *Games* library right in the browser, with
[EmulatorJS](https://github.com/EmulatorJS/EmulatorJS). No ROMs or BIOS files are included: you
add your own.

## Install

*Admin → Plugins → Emulators → Install* downloads EmulatorJS 4.2.3 and its cores from npm
(about 53 MB, fixed versions and sha256). The plugin needs the *Games* plugin.

## Systems

| System | File types | Core |
|---|---|---|
| Game Boy Advance | `.gba` | mGBA |
| Game Boy / Color | `.gb`, `.gbc` | mGBA |
| NES | `.nes`, `.fds`, `.unf` | FCEUmm |
| Super Nintendo | `.sfc`, `.smc` | Snes9x |
| Mega Drive, Master System, Game Gear | `.md`, `.gen`, `.smd`, `.sms`, `.gg` | Genesis Plus GX |
| Nintendo 64 | `.n64`, `.z64`, `.v64` | Mupen64Plus-Next |
| Nintendo DS | `.nds` | melonDS |
| PlayStation | `.chd`, `.cue` (with its `.bin` files), `.m3u` | PCSX-ReARMed |
| PSP | `.iso`, `.cso`, `.pbp` | PPSSPP |

A game is a folder (or a single file) directly in the library, as before. In a folder the
largest file with a known type is the ROM; a `.cue` or `.m3u` takes the other files of the
folder along. A `.zip` or `.7z` counts when its name shows the system (`Pokemon.gba.zip`).

Every game with a ROM gets a **Play** button on the *Games* page.

## Saves

Saves (battery memory, `.srm`, written every minute and when you leave) and save states (the
*Save state* button) go into the library:

```
Games/
  Saves/<your e-mail name>/<game>/<game>.srm
  Saves/<your e-mail name>/<game>/<game>.state
```

Every save is a new version of the same file, so an older save can be restored from *Files →
Versions*. Someone who may only read the library gets the saves in their own Files under
`Games/Saves/<library>/<game>/`. The `Saves` and `BIOS` folders are not games.

## BIOS (optional)

The cores run without a BIOS (high-level emulation), which is enough for most games. For better
compatibility put your own BIOS in `BIOS/` in the library, named after the system:
`BIOS/psx.bin`, `BIOS/gba.bin`, or `BIOS/nds.zip` (with `bios7.bin`, `bios9.bin` and
`firmware.bin`).

## GPU and performance

Emulation runs on the player's device (WebAssembly), the picture and filters on that device's GPU
(WebGL). The server only serves files: it needs no GPU and does no transcoding. The setting
*Picture filter* sets a default shader for everyone, e.g. `2xScaleHQ.glslp`, `4xScaleHQ.glslp`
or `sabr` (upscaling) or `crt-easymode.glslp` (old TV); players can change it in the menu.
*Use WebGL 2* can be turned off for old devices (PSP always needs WebGL 2).

PSP uses threads and therefore `SharedArrayBuffer`: the player page (`/emulator/`) is served with
`Cross-Origin-Opener-Policy: same-origin` and `Cross-Origin-Embedder-Policy: require-corp`.
Behind your own reverse proxy, keep those headers. N64, DS and PSP need a reasonably fast device;
a PSP game is loaded into the browser's memory in full.
