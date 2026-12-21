# Multilingual (13/12)

Request from Jonas: the app and the documentation multilingual, first Dutch and English; a
language per user, a default language per installation, English as the default for the public
release; more languages later with only a translation file.

## Which language applies (web app)

1. the language of the account (account menu → Language; stored with the account and on the
   device);
2. the choice on this device (`localStorage platform-locale`);
3. the **default language of the installation**: *Admin → Overview → Branding → Default language*
   (setting `branding.locale`), otherwise `PLATFORM_DEFAULT_LOCALE`. `GET /api/v1/branding`
   (public) returns it as `locale`; the app remembers it (`platform-locale-install`) and reloads
   once when it changes (`applyInstallLocale`, `web/src/i18n/locale.ts`);
4. the browser's first language, if the app knows it;
5. otherwise **English**.

## Texts

No text in the code: everything through `t("area.key")` with dictionaries per area in
`web/src/i18n/areas/<area>.nl.ts` (the source, with the types) and `<area>.en.ts`
(`satisfies Translation<typeof nl>`: a missing key is a type error). CI checks with
`npm run check:i18n -- --strict` that there are no loose texts in the components. API error codes
get their English text in `web/src/i18n/errors/<area>.ts`.

## Adding a language (e.g. French)

1. `LOCALES` in `web/src/i18n/locale.ts` and `Locale` in `web/src/i18n/types.ts`: add `"fr"`;
2. per area a `<area>.fr.ts` (a copy of `.en.ts`, translated), and `shell.language.fr`;
3. the API: the `Literal` of `locale` in `api/app/routers/auth.py` and `LOCALES` in
   `api/app/routers/branding.py`;
4. the documentation: a `languages` line in `mkdocs.yml` and `<page>.fr.md`.

The Android app uses the usual `values-<language>/strings.xml`.
