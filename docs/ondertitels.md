# Subtitles in Dutch

Bugfix round 1 of 8/12, point 3. The maintainer: "subtitles should be better too, I find almost none in
Dutch compared to Plex", "media should scan whether Dutch subtitles are available and have Whisper
do the ones that are not in its slot", "Dutch subs on by default for every series and movie".

Why there were so few: only OpenSubtitles (20 downloads per day with a free account, 5 without),
and without IMDb or TMDB id there was no search at all (the ids only came with online lookup,
#371). Now:

1. **More sources**, with the same ranking for all.
2. **Search by title** when there is no id, checking title, year, season and episode.
3. **Fill up**: what the sources do not find, the platform translates from another subtitle, or
   Whisper makes one in its window and the platform translates it.
4. **Overview** on /beheer → Media: how many movies and episodes have one, and which do not.
5. **On by default** in the player, per profile.

## Sources

| Source | Where | What | Limit |
|------|------|-----|-------|
| OpenSubtitles | core, `api/app/arr/opensubs.py` | movies and series; key + account at /beheer → Media → Subtitles | 20 downloads per day (free account), 5 without account |
| Podnapisi | plugin `ondertitelbronnen`, `api/app/arr/bronnen/podnapisi.py` | movies and series, without account | no fixed one |
| Addic7ed via Gestdown | same, `gestdown.py` | series only, without account (Gestdown is an open API for Addic7ed) | Gestdown throttles itself |
| SubDL | same, `subdl.py` | movies and series; free API key (account on subdl.com → API) | 2000 requests per day |

The plugin **Extra subtitle sources** (Admin → Plugins, category Media) is built in and on by
default, with Podnapisi and Gestdown on and SubDL off without key. Off = only OpenSubtitles and
this code not loaded. The sources hang on the hook `subtitle_source`
(`app.arr.bronnen:sources(options)` gives a list of `Source`, see `api/app/arr/subsource.py`).

The SubDL key is a plugin secret: it is never in a log, an error message or a stored reference
(the URL of a download is stored without query).

Firewall (outgoing HTTPS): `api.opensubtitles.com` (as before), `www.podnapisi.net`,
`api.gestdown.info`, `api.subdl.com` and `dl.subdl.com`.

## Searching and choosing

`api/app/arr/subs.py`, every 10 minutes from the media management round (in the cluster on one
node), at most 6 videos per round, newest first. The languages come from the OpenSubtitles
setting (Dutch and English by default), also when OpenSubtitles has no key.

- With an id (IMDb, TMDB, for series TVDB) each source searches by id; without id by title (+ year
  for movies, + season and episode for series). A hit by title only counts when the title matches
  (without articles and punctuation) and the year differs by at most one.
- Ranking across all sources together: same file (the OpenSubtitles hash) > the same release
  (group, source such as BluRay/WEB, resolution) > not for the hearing impaired > trusted uploader
  > most downloaded. On a tie OpenSubtitles goes last (the daily limit is scarce).
- A source that says "limit reached" or "key wrong" pauses until the next day or an hour; the
  other sources keep searching. If no source answers at all, the round remembers nothing and
  retries later. Nothing found = a row `none` in `arr_subtitle`, and again later (with a growing
  wait).
- A found subtitle goes as `<name>.<language>.srt` next to the video, as the owner of the video. If
  there is a package (zip) behind it, the round picks the file of the right episode.

## Filling up until every video has a Dutch one

`api/app/arr/subfill.py` and `api/app/arr/whisper.py`. Needed: the plugin **Subtitles with
Whisper** on, with **Automatic** on and target language **Dutch** (Admin → Media → Automatic
subtitles; the target language is Dutch by default).

Every 30 minutes the app checks which movies and episodes still have no Dutch subtitle after the
sources searched and found nothing. Not when the audio is already Dutch.

1. **Translate first** (Translate first on, default): if there is a subtitle in another language
   (English first, a separate file before an embedded track, preferably not for the hearing
   impaired), the translation engine of Tools → Translate (the own local engine or LibreTranslate)
   translates it to Dutch. No graphics card needed. Result: `<name>.nl.vertaald.srt`. Task
   `ondertitels.vertalen` (queue media_net), at most 20 per round.
2. **Otherwise Whisper**: the video goes into the subtitler's queue and is transcribed in the
   spoken language in the GPU window (:20-:35). Then the platform translates it to Dutch:
   `<name>.nl.whisper.srt`. At most 5 new per round and 20 in the queue at once.
3. If translating fails (no engine, or the engine does not know the pair), the video still goes to
   Whisper; with target language English Whisper translates itself.

A translated or Whisper subtitle counts as Dutch: the sources no longer search for that video
afterwards (no "upgrade" to a real one, as Bazarr can; that is work for later).

## Overview on /beheer → Media

Block **Subtitles in Dutch** (`web/src/admin/SubtitlesBlock.tsx`,
`GET /api/v1/admin/arr/subtitles`): how many movies and episodes have one (separate or embedded,
not forced), how many are spoken in Dutch, the sources with their state (found today, downloads
left, paused until), what happens with missing ones, and the 30 newest without one with their
state. **Search now** (`POST …/subtitles/search`) runs a round right away (search, then translate
or Whisper); **Count again** recomputes the count (otherwise two minutes old).

For an own dashboard or homepage in the LAN: the plugin **Status address in the LAN** gives the
OpenSubtitles counters without login at
`http://<address of the platform>/api/v1/status/opensubtitles` (`docs/statusadres.md`).

## On by default in the player

A preference per profile (setting `media_prefs:<user>`, `GET/PUT /api/v1/media/prefs` with the
profile in `X-Media-Profile`): `subtitles` = a language (default `nl`) or `off`. The player picks
the subtitle in that language for every movie and episode (not when the audio is already in that
language; a forced one goes first if there is one), and the Subtitles menu has **Always Dutch
subtitles** to turn it on or off for that profile. Choosing another one while watching does not
change the preference.

## Tests

`api/tests/arr/test_subs.py`, `test_subsources.py` (fake answers from each source),
`test_subfill.py`; web `src/player/tracks.test.ts`, `src/admin/subtitles.test.ts`; e2e
`e2e/test_ondertitels_nl.py`. The e2e server asks nothing of real sources
(`e2e/media_harness.py` turns Podnapisi and Gestdown off).
