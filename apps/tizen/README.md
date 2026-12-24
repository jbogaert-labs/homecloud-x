# apps/tizen: the app for Samsung TVs (Tizen)

English · [Nederlands](README.nl.md)

A small Tizen web app that opens the **platform's TV mode** (`<platform>/tv`), just like the
[webOS app](../webos/README.md) does on LG TVs. Everything you see on the TV comes from the
platform itself: the media rows, the player and control with the remote. That way the TV gets
every platform update right away, without reinstalling the app.

## Files

- `config.xml`: the app's details (Tizen package `PlatfrmTV0`, app id `PlatfrmTV0.Platform`) and
  the privileges: internet and `tv.inputdevice` (the media and colour keys of the remote).
- `index.html`: chooses and remembers the platform's address, registers the remote's keys and
  then opens `/tv?app=tizen`. Dutch or English, following the TV's language.
- `config.js`: the address in advance (optional). Leave it empty and the app asks for it at the
  first start.
- `icon.png`: the icon.

## Installing on the TV

Samsung TVs only install signed apps, so the platform cannot hand out a ready-made `.wgt` the way
it builds the webOS `.ipk`. You sign it once with your own (free) Samsung certificate:

1. Install **Tizen Studio** with the *TV Extensions* and the *Samsung Certificate Extension*
   (Package Manager). Create a certificate profile of type *Samsung* in the Certificate Manager,
   with the TV's DUID (Device Manager → the TV → *Permit to install applications* does this for
   you).
2. Put the TV in **Developer Mode**: in *Apps*, press `1 2 3 4 5` on the remote, turn Developer
   mode on and enter the IP address of your computer. Restart the TV.
3. Build and install, from the root of the repository:
   ```sh
   tizen package -t wgt -s <your-profile> -- apps/tizen
   sdb connect <tv-ip>
   tizen install -n apps/tizen/HomeCloud-X.wgt -t <tv-name>
   ```
   (`sdb devices` shows the TV's name.)
4. Start **HomeCloud-X** on the TV. The first time: enter the address and sign in as in the browser.

Choosing another address: press the **red button** while the app starts.

## Keys

The TV mode of the platform (`web/src/tv/tv.ts`) handles the same keys as on webOS: arrows, OK,
Back (10009 on Tizen: close a dialog, page back, close the app on the home screen),
Play/Pause/Stop/Forward/Rewind in the player, green = subtitles, yellow = sharpen, blue = info,
and Channel +/– in live TV. `index.html` registers the media and colour keys before it opens the
platform; without that Tizen does not pass them to the page.

If Back on the home screen does not close the app on your model (some firmware gives the opened
page no access to the Tizen API), use the remote's Home or Exit button.

## Which TVs

`required_version` is 6.0 (2021 models). As with webOS, TV mode is the platform's normal web app,
built for recent browsers (roughly Chromium 111 or newer); on Samsung TVs that is Tizen 8.0
(2024 models) or newer. On an older TV the screen may stay empty after connecting; that needs a
separate build for an older Chromium (Vite `build.target`).

## Android TV and Google TV

Need no separate app: the [Android app](../android/README.md) is in the TV launcher and has a TV
layout (menu on the left, remote control, always dark).

## Licence

GNU AGPL-3.0, like the rest of the platform: see [LICENSE](../../LICENSE).
