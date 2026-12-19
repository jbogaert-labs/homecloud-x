"""Plugin muziekherkenning (Muziek → Herkennen): welk nummer is dit, en wat lijkt erop.

- **Herkennen** (bronnen.py): een opname van de microfoon of een stukje audio. Met een token van
  AudD (gratis 300 herkenningen, daarna betalend) gaat het fragment naar AudD, dat ook een
  opname met achtergrondgeluid herkent (zoals Shazam). Zonder token, of voor een bestand uit je
  bibliotheek, maakt de worker een Chromaprint-vingerafdruk (vingerafdruk.py, ffmpeg) en vraagt
  de server die op bij AcoustID (gratis sleutel voor een open-source app). AcoustID is gemaakt
  voor volledige, propere audio: een opname met de microfoon vindt het vaak niet.
- **Ontdekken** (zoals Spotify): per artiest (MBID van MusicBrainz) gelijkaardige artiesten van
  ListenBrainz (LB Radio, zonder sleutel) en, met een gratis token van ListenBrainz, de meest
  beluisterde nummers. Elk nummer zegt of het in je bibliotheek staat (dan speel je het meteen),
  anders zoek je het op YouTube.
- **Radio** (bibliotheek.py): een rij uit je eigen bibliotheek met nummers van de artiest en
  van gelijkaardige artiesten.
- **Geschiedenis** (geschiedenis.py): wat je herkende, per gebruiker in de eigen map van de
  plugin (data_dir/muziekherkenning), hooguit 100. Geen migratie.

Er gaat alleen iets naar buiten als de plugin aan staat (standaard uit): het fragment of de
vingerafdruk, en MBID's of een artiestnaam. Nooit een gebruikersnaam of e-mailadres.
"""
