# Translating with the built-in engine (plugin `vertalen-lokaal`)

Translating (Tools → Translate, and right-click → Translate in Files for .txt, .md, .srt and .vtt)
works without a LibreTranslate server: the plugin "Translate (own engine)" runs open translation
models (OPUS-MT) on the server's own processor.

## Turning it on

1. Admin → Plugins → turn on "Translate (own engine)" (off by default).
2. Under the setting **Languages** fill in the codes, e.g. `nl, fr, de` (default `nl`). English
   is always included; other pairs go through English (nl → fr = nl → en → fr).
3. Within a few minutes the plugin fetches (and after that every hour whatever is still missing):
   - the compute core (ctranslate2 4.9.1, sentencepiece 0.2.3, numpy 2.2.6, PyYAML 6.0.2): fixed
     wheels from PyPI, each checked with sha256 (`app/translate/local.py`), ~50 MB together;
   - per language two models (language → en and en → language) from the Argos Translate index
     (`argospm-index`, OPUS-MT already converted), each ~100 to 300 MB.

Everything is in `<DATA_ROOT>/plugins/vertalen-lokaal/`. An admin sees the state ("ready",
"busy" or the error) on the Translate page and in the Settings window.

## How it works

- With the plugin on and at least one model, Translate uses the own engine; otherwise (or with
  the plugin off) the LibreTranslate server from Settings, if there is one.
- Translating happens in a separate process (`app/translate/local_worker.py`, `python -I`), one at
  a time, per sentence; the compute core never enters the API process.
- "Detect automatically" looks at common small words of the installed languages.
- Linux on x86_64 and arm64 (for example a Raspberry Pi 4 or 5 with a 64-bit system; slower there).
  On arm64 the compute core is in `runtime-<cp>-aarch64/`, so nodes of both kinds can share one data
  folder.
- Other apps can use it as a LibreTranslate server: plugin `vertaal-api`, see
  [tools.md](tools.md#part-3-translate-libretranslate-like).

## Problems

- "Download failed": the server cannot reach `files.pythonhosted.org`,
  `raw.githubusercontent.com` or `argos-net.com`. The plugin tries again after ten minutes.
- "No model for xx→en": that language is not in the Argos index.
