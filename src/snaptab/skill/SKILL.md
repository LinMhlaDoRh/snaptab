---
name: snaptab
description: >-
  Near-zero-token browser, web, and Windows desktop CLI (`snaptab`). Controls
  live Chrome/Edge/Brave tabs without CDP prompts or screenshots, reads/searches
  the web with 0 RAM, and drives Windows apps via UI Automation.
---

# SnapTab (`snaptab`)

Always pick the lowest-token command:

- **Read / search (0 RAM)**: `snaptab read <url> [--grep <pat>] [--subtitles] [--full]` (auto-extracts SSR/JSON-LD + ETag 304 cache) | `snaptab search [github|youtube|hn|wiki|arxiv|so|reddit] "<q>"`
- **Live tabs (MV3 bridge)**: `snaptab go <url|kw> --snap` | `snaptab --attach tabs` | `snap [--detail minimal|summary|full] [--viewport-only] [--only inputs|buttons|links] [--match <re>] [--diff] [--since <seq>] [--all]` (pierces Shadow DOM, folds repeating cards to TOON, detects loops)
- **Extract / act / verify**: `grep <pat>` | `forms` | `tables` | `fetch <url>` | `upload <file>` | `dismiss-cookies` | `click <ref> --settle --diff [--cache-as <intent>]` | `fill <ref> "<txt>" --settle --diff [--cache-as <intent>]` | `replay <intent>` (0-token self-healing) | `assert [--url-contains <s>] [--text-contains <s>] [--exists <sel>]`
- **Batch / 0-token macros**: `snaptab --attach run --file steps.json` (supports `app.*` desktop steps) | `snaptab macro save|run|list`
- **Windows desktop (0 screenshots)**: `snaptab app installed [--match <kw>]` (prefer `[cli]`) | `app windows` | `app snap [win] [--diff]` | `app click|fill|keys` | `app autostart`
- **Health / help**: `snaptab doctor` | `snaptab <cmd> --help`

Rules: prefer `grep`/`forms`/`--diff`/`--settle`; never screenshot unless asked; never stop the bridge unless asked; halt on CAPTCHAs/human-verification gates.
