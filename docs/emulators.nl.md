# Emulators

De plugin **Emulators** speelt je eigen ROMs uit een bibliotheek *Games* in de browser, met
[EmulatorJS](https://github.com/EmulatorJS/EmulatorJS). Er zitten geen ROMs of BIOS-bestanden
bij: die zet je er zelf in.

## Installeren

*Beheer → Plugins → Emulators → Installeren* haalt EmulatorJS 4.2.3 en de cores op van npm
(ongeveer 53 MB, vaste versies en sha256). De plugin heeft de plugin *Games* nodig.

## Systemen

| Systeem | Bestanden | Core |
|---|---|---|
| Game Boy Advance | `.gba` | mGBA |
| Game Boy / Color | `.gb`, `.gbc` | mGBA |
| NES | `.nes`, `.fds`, `.unf` | FCEUmm |
| Super Nintendo | `.sfc`, `.smc` | Snes9x |
| Mega Drive, Master System, Game Gear | `.md`, `.gen`, `.smd`, `.sms`, `.gg` | Genesis Plus GX |
| Nintendo 64 | `.n64`, `.z64`, `.v64` | Mupen64Plus-Next |
| Nintendo DS | `.nds` | melonDS |
| PlayStation | `.chd`, `.cue` (met zijn `.bin`-bestanden), `.m3u` | PCSX-ReARMed |
| PSP | `.iso`, `.cso`, `.pbp` | PPSSPP |

Een spel is zoals voorheen een map (of één bestand) direct in de bibliotheek. In een map is het
grootste bestand met een bekend type de ROM; een `.cue` of `.m3u` neemt de andere bestanden van
de map mee. Een `.zip` of `.7z` telt als de naam het systeem verraadt (`Pokemon.gba.zip`).

Elk spel met een ROM krijgt op de pagina *Games* een knop **Spelen**.

## Saves

Saves (het batterijgeheugen, `.srm`, elke minuut en bij weggaan bewaard) en savestates (de knop
*Save state*) komen in de bibliotheek:

```
Games/
  Saves/<je e-mailnaam>/<spel>/<spel>.srm
  Saves/<je e-mailnaam>/<spel>/<spel>.state
```

Elke keer bewaren is een nieuwe versie van hetzelfde bestand, dus een oudere save haal je terug
via *Bestanden → Versies*. Wie de bibliotheek alleen mag lezen, krijgt de saves in zijn eigen
Bestanden onder `Games/Saves/<bibliotheek>/<spel>/`. De mappen `Saves` en `BIOS` zijn geen
spellen.

## BIOS (optioneel)

De cores werken zonder BIOS (high-level emulatie); voor de meeste spellen volstaat dat. Voor
betere compatibiliteit zet je je eigen BIOS in `BIOS/` in de bibliotheek, genoemd naar het
systeem: `BIOS/psx.bin`, `BIOS/gba.bin`, of `BIOS/nds.zip` (met `bios7.bin`, `bios9.bin` en
`firmware.bin`).

## Gpu en snelheid

De emulatie draait op het toestel van de speler (WebAssembly), het beeld en de filters op de gpu
van dat toestel (WebGL). De server levert alleen bestanden: hij heeft geen gpu nodig en zet niets
om. De instelling *Beeldfilter* kiest een standaardshader voor iedereen, bv. `2xScaleHQ.glslp`,
`4xScaleHQ.glslp` of `sabr` (opschalen) of `crt-easymode.glslp` (oude tv); spelers kunnen hem
in het menu veranderen. *WebGL 2 gebruiken* kan uit voor oude toestellen (PSP heeft altijd
WebGL 2 nodig).

PSP gebruikt threads en dus `SharedArrayBuffer`: de spelerpagina (`/emulator/`) komt met
`Cross-Origin-Opener-Policy: same-origin` en `Cross-Origin-Embedder-Policy: require-corp`. Laat
die koppen staan achter je eigen reverse proxy. N64, DS en PSP vragen een redelijk snel toestel;
een PSP-spel wordt helemaal in het geheugen van de browser geladen.
