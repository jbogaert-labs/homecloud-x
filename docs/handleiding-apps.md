# The platform apps: guide

For whoever uses the platform (family, friends). The technical explanation for the admin is in
`docs/runbooks/client-apps.md`. You get the platform's address from the admin (the same at home
and on the road, for example `https://media.example.com`).

## Android (phone and tablet)

**Installing.** Open the platform in your phone's browser, log in and go to **Account → Apps** (or
`/apps`). Tap *Android*. Android asks once whether the browser may install apps: say yes. The app
reports updates itself at start.

**Logging in.** Fill in the platform's address, then your e-mail and password (and the 2FA code if
you have one). If the platform has "Log in with Authentik", tap that button: you log in in the
browser and come back to the app by itself.

**Movies and series.** On the start: continue watching, next episode, recently added. The
magnifier searches everything; in a library you search and sort at the top. In the player:
- the button at the top right chooses language, subtitles (size, background, too early or too
  late) and quality;
- double-tap left or right skips 10 seconds;
- at the end of an episode the next one starts after 10 seconds (tap to cancel);
- press "home" and the movie keeps playing in a small window.

**Watching and listening offline.** Long-press a poster → *Download for offline*; for a series a
whole season is possible. On an album: *Offline*. Everything is on the **Offline** page, also
without connection. By default the app only downloads over Wi-Fi (switch at the top of that page).

**Music.** Tab *Music*: albums, search by album or artist, play, or *Play next* / *Add to end*.
Tap the bar at the bottom for the queue, repeat, shuffle and the sleep timer. In the car it works
with Android Auto.

**Files.** Tab *Files*: open folders, search (magnifier; in a folder only there), sort by name,
date or size, view photos (swipe, pinch to zoom), read pdf and text, open other files with an app
on your phone (e.g. Word), create a new folder, upload (button at the bottom). At the top you see
how far an upload is; the cross stops it. Long-press a file: *Share link* (a link to view, for
someone without account; without end or for 1 or 7 days, and that is also where you revoke a
link), *Save to phone*, move, copy to another folder, *Versions* (restore older content), *Edit in
the browser* (Word, Excel, PowerPoint), rename or move to the trash (restore via *Trash* at the
top of Files). Sharing something from another app → *To the platform*: it lands in the folder
"Gedeeld vanaf Android".

**Shared with me.** At the top of *Files* is *Shared with me*: the folders and files someone
shared with you. You see from whom, and whether you may put something in it too.

**Sync.** In *Sync* you turn on camera upload (new photos go to "Camera uploads" by themselves) or
keep a folder of your phone in sync with a folder on the platform.

**Quick open.** Long-press the app icon: straight to music, offline or live TV. On the home screen
you can place the widget *Continue watching* (long-press an empty spot → Widgets → HomeCloud-X): tap
a movie and it continues playing.

**Locking.** In *Sync* → *Security* → *Lock app*. On opening, and when the app was away for more
than a minute, it asks for your fingerprint, face or your phone's PIN. In "recent apps" you then
see no content. That only works when your phone itself has a screen lock.

## Android TV and Google TV

The same app. Install with the app *Downloader* on the TV (address of the APK from `/apps`).
Choose with the arrows, OK opens; in the player OK shows the buttons.

## LG TV (webOS)

The admin installs the TV app (that requires an LG developer account). Then: open the app
*HomeCloud-X*; the first time fill in the address. If the app says there is a new version, ask the
admin to install it; you can just keep watching.

## Computer (Windows, Linux, macOS)

**Installing.** On `/apps` download the file for your computer and open it. The icon is then in
the system tray (bottom right on Windows).

**Syncing a folder.** Open the window (click the icon) → log in → choose a folder. What you put in
that folder is also on the platform, and the other way round. If a file changed on both sides,
both versions stay: you get a notification, and the one from your computer is on the platform as
a copy with "conflict" in the name. The window has the list of conflicts, with a button to open
the folder.

**System tray.** *Sync now*, *Pause sync* (for example on a slow connection) and *Start at
login*. Hovering over the icon shows when it last synced.

**More folders.** With *Another folder* you sync a second (or third) folder, each with its own
folder on the platform. *No longer* only stops syncing: the files stay, on your computer and on
the platform.

**Skipping something.** Put a text file `.platformignore` in the folder with one pattern per line,
for example `*.tmp`, `node_modules/` (a folder) or `Werk/oud/*`. Whatever matches stays where it
is and does not go along. Office temporary files (`~$…`) are always skipped.

**How far is it?** During a round the window shows which file is busy and what percentage. If
syncing fails (e.g. no internet), you get one notification; the app retries by itself at the next
round.

**Slow connection.** Fill in a limit at *At most this many KB/s* (for example 500), then the sync
leaves the rest of your connection free. 0 is no limit.

## iPhone and iPad

No separate app: open the platform in Safari, tap *Share* → *Add to Home Screen*. It then works
like an app.

## Help

- **Logging in fails:** is the address right (with `https://`)? Does it work in the browser?
- **A movie does not play:** choose a lower quality in the player; the error message says what is
  wrong and what you can do.
- **Something else:** send the admin what you did and what the app said. On the computer: window
  → *Open log* and send along today's file.
