# apps/tizen: de app voor Samsung-tv's (Tizen)

[English](README.md) · Nederlands

Een kleine Tizen-webapp die de **tv-stand van het platform** opent (`<platform>/tv`), zoals de
[webOS-app](../webos/README.nl.md) dat op LG-tv's doet. Alles wat je op de tv ziet, komt van het
platform zelf: de rijen met media, de speler en de bediening met de afstandsbediening. Zo krijgt
de tv elke update van het platform meteen, zonder de app opnieuw te installeren.

## Bestanden

- `config.xml`: de gegevens van de app (Tizen-pakket `PlatfrmTV0`, app-id `PlatfrmTV0.Platform`)
  en de rechten: internet en `tv.inputdevice` (de media- en kleurtoetsen van de
  afstandsbediening).
- `index.html`: kiest en onthoudt het adres van het platform, meldt de toetsen van de
  afstandsbediening aan en opent dan `/tv?app=tizen`. Nederlands of Engels, volgens de taal van de
  tv.
- `config.js`: het adres op voorhand (mag leeg). Leeg: de app vraagt het bij de eerste start.
- `icon.png`: het pictogram.

## Op de tv installeren

Samsung-tv's installeren alleen ondertekende apps. Het platform kan dus geen kant-en-klaar `.wgt`
geven zoals het de webOS-`.ipk` maakt. Je ondertekent het één keer met je eigen (gratis)
Samsung-certificaat:

1. Installeer **Tizen Studio** met de *TV Extensions* en de *Samsung Certificate Extension*
   (Package Manager). Maak in de Certificate Manager een certificaatprofiel van het type
   *Samsung*, met de DUID van de tv (Device Manager → de tv → *Permit to install applications*
   doet dat voor je).
2. Zet de tv in **ontwikkelaarsmodus**: in *Apps* druk je `1 2 3 4 5` op de afstandsbediening,
   zet je Developer mode aan en vul je het IP-adres van je computer in. Herstart de tv.
3. Bouwen en installeren, vanuit de hoofdmap van de repository:
   ```sh
   tizen package -t wgt -s <je-profiel> -- apps/tizen
   sdb connect <ip-van-de-tv>
   tizen install -n apps/tizen/HomeCloud-X.wgt -t <naam-van-de-tv>
   ```
   (`sdb devices` toont de naam van de tv.)
4. Start **HomeCloud-X** op de tv. De eerste keer: vul het adres in en log in zoals in de browser.

Een ander adres kiezen: druk op de **rode knop** terwijl de app start.

## Toetsen

De tv-stand van het platform (`web/src/tv/tv.ts`) kent dezelfde toetsen als op webOS: pijltjes,
OK, Terug (10009 op Tizen: venster dicht, pagina terug, de app sluiten op het beginscherm),
Afspelen/Pauze/Stop/Vooruit/Terugspoelen in de speler, groen = ondertitels, geel = scherper,
blauw = info, en Kanaal +/– bij live tv. `index.html` meldt de media- en kleurtoetsen aan voor
het het platform opent; anders geeft Tizen ze niet aan de pagina.

Sluit Terug op het beginscherm de app niet op jouw model (sommige firmware geeft de geopende
pagina geen toegang tot de Tizen-API), gebruik dan de knop Home of Exit van de afstandsbediening.

## Welke tv's

`required_version` is 6.0 (modellen van 2021). Zoals bij webOS is de tv-stand de gewone web-app
van het platform, gebouwd voor recente browsers (ongeveer Chromium 111 of nieuwer); op
Samsung-tv's is dat Tizen 8.0 (modellen van 2024) of nieuwer. Op een oudere tv kan het scherm leeg
blijven na het verbinden; daarvoor is een aparte build voor een oudere Chromium nodig (Vite
`build.target`).

## Android TV en Google TV

Hebben geen aparte app nodig: de [Android-app](../android/README.nl.md) staat in de
tv-launcher en heeft een tv-indeling (menu links, bediening met de afstandsbediening, altijd
donker).

## Licentie

GNU AGPL-3.0, zoals de rest van het platform: zie [LICENSE](../../LICENSE).
