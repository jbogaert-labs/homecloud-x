# Technical explanation (plugin `uitleg`)

Request from Jonas (6-12): more technical explanation of the features, e.g. for Requests that
Prowlarr searches the torrents and qBittorrent downloads them, useful when looking for faults.

## What it does

With the plugin on, every page header has a **How does this work?** button (icon *info*). The
dialog shows for that page:

- what the feature is and which parts take part;
- how it goes, step by step;
- where you set it up and check it (which block in /beheer, ClusterForge);
- what to do when it does not work;
- which plugins belong to it and whether they are on or off.

With the dropdown you can read any other topic (also those without a page of their own, such as
AI upscaling, Whisper and NAS access).

## Code

| Where | What |
|-------|------|
| `web/src/uitleg/topics.ts` | topics, which paths and which plugins belong to them |
| `web/src/i18n/areas/uitleg.nl.ts` / `.en.ts` | the texts (each line of `how` and `trouble` is a bullet) |
| `web/src/uitleg/ExplainDialog.tsx` | the dialog (own chunk, only loaded on a click) |
| `web/src/ui/PageTitle.tsx` | the button, only when the plugin is on |
| `api/app/plugins/catalog.py` | plugin `uitleg`: no routes, jobs or migrations |

A new topic: an id in `TOPIC_IDS`, a line in `TOPICS` and the texts in both languages. The test
`topics.test.ts` checks that every topic has a text.

Cost: the button in the shell (±0.2 KB in the first load); the texts are in a chunk of their own.
