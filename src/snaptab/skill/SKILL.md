---
name: snaptab
description: >-
  Near-zero-token browser, web, and Windows desktop CLI (`snaptab`). Controls
  live Chrome/Edge/Brave tabs without CDP prompts or screenshots, reads/searches
  the web with 0 RAM, and drives Windows apps via UI Automation.
---

# SnapTab (`snaptab`)

Always pick the lowest-token command:

- **Read / search (0 RAM)**: `snaptab read <url> [--grep <pat>] [--subtitles] [--full]` | `snaptab search [github|youtube|hn|wiki|arxiv|so|reddit] "<q>"`
- **Live tabs (MV3 bridge)**: `snaptab go <url|kw> --snap` | `snaptab --attach tabs` | `snap [--only inputs|buttons|links] [--match <re>] [--diff] [--all]` (auto-scopes to active modals & collapses repeated feed items)
- **Extract / act**: `grep <pat>` | `forms` | `tables` | `fetch <url>` | `upload <file>` (CSP-safe, no OS file picker) | `click <ref> --settle --diff` | `fill <ref> "<txt>" --settle --diff`
- **Batch / 0-token macros**: `snaptab --attach run --file steps.json` (supports `app.*` desktop steps) | `snaptab macro save|run|list`
- **Windows desktop (0 screenshots)**: `snaptab app installed [--match <kw>]` (prefer `[cli]`) | `app windows` | `app snap [win] [--diff]` | `app click|fill|keys` | `app autostart`
- **Health / help**: `snaptab doctor` | `snaptab <cmd> --help`

Rules: prefer `grep`/`forms`/`--diff`/`--settle`; never screenshot unless asked; never stop the bridge unless asked; halt on CAPTCHAs/human-verification gates.
