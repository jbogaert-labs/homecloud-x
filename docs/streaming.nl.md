# Streaming

De plugin **Streaming** (standaard uit) zet een pagina *Streaming* in *Media* met Stremio,
Netflix, Prime Video, Apple TV, Disney+, YouTube, Spotify, Apple Music, Deezer, SoundCloud, Tidal
en YouTube Music. Zet hem aan bij *Beheer → Plugins → Streaming*.

## Wat kan ingebed en wat niet

| Dienst | In de web-app | Android-app (telefoon en Android TV) |
|---|---|---|
| Netflix, Prime Video, Apple TV, Disney+, YouTube Music | Opent in een eigen venster | Start de app van de dienst |
| YouTube | Site in een eigen venster; een link van een video of afspeellijst wordt een speler | Start de app |
| Spotify, Apple Music, Deezer, SoundCloud, Tidal | Webspeler in een eigen venster; een link wordt de eigen speler van de dienst in de pagina | Start de app; bewaarde links openen erin |
| Stremio | Ingebed als de site het toestaat, anders een eigen venster | Start de Stremio-app |

Netflix en de andere betaalde videodiensten verbieden dat een andere site hen toont
(`X-Frame-Options` / `frame-ancestors`), en hun video staat achter DRM (Widevine, PlayReady,
FairPlay): die speelt alleen op hun eigen site of in hun eigen app. Het platform omzeilt dat
niet. Inloggen en afspelen gebeuren daar, zoals altijd.

Muziekdiensten maken zelf spelers om in te bedden. Bij **Mijn spelers** plak je een link van een
nummer, album, afspeellijst, artiest of podcast; die wordt zo'n speler. Volledige nummers hoor je
als je in dezelfde browser bij die dienst bent ingelogd, anders fragmenten.

Voor Stremio en eigen diensten kijkt de server bij het openen de headers van de site na en bedt
hij ze alleen in als de site het toestaat. Om te kijken heeft Stremio een streaming-server nodig:
de Stremio-app op je computer of een eigen container, te kiezen in Stremio bij *Instellingen →
Streaming-server*.

## Instellingen

- **Getoonde diensten**: ids met komma's ertussen, in de volgorde van de pagina (`stremio,
  netflix, prime, appletv, disney, youtube, spotify, applemusic, deezer, soundcloud, tidal,
  ytmusic`). Leeg: allemaal.
- **Adres van Stremio Web**: leeg is `https://web.stremio.com`. Gebruik voor een eigen Stremio
  Web https op hetzelfde domein als media.
- **Eigen diensten**: `Naam|https://adres|android.pakket`, gescheiden door puntkomma's. Het
  Android-pakket mag weg; ermee start de Android-app die app.

## Client-apps

- **Android** (0.11.0): een knop *Streaming* op het tabblad Media. Een tik start de app van de
  dienst (op Android TV eerst zijn tv-app, bv. `com.netflix.ninja`); staat die er niet op, dan
  opent de site, en anders de Play Store.
- **Desktop** (0.7.0): vensters die de web-app opent (zoals Netflix) gaan naar je gewone
  browser, waar DRM en je logins werken.
- **Tv-apps (webOS, Tizen)**: de browser van de tv kan geen andere tv-apps starten; open Netflix
  en de andere met hun eigen tv-app. Je muziekspelers werken wel op de pagina.
