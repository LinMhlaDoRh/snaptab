---
name: snaptab
description: >-
  Near-zero-token browser, web, and Windows desktop CLI (`snaptab`). Controls
  live Chrome/Edge/Brave tabs without CDP prompts or screenshots, reads/searches
  the web with 0 RAM, and drives Windows apps via UI Automation.
---

# SnapTab (`snaptab`)

Always pick the lowest-token command:

- **Read / search (0 RAM)**: `snaptab read <url> [--grep <pat>] [--subtitles] [--full]` (auto-extracts `__NEXT_DATA__`/RSC Flight/JSON-LD + ETag 304) | `snaptab search [github|youtube|hn|wiki|arxiv|so|reddit] "<q>"`
- **Live tabs (pinned MV3 + Native Messaging)**: `snaptab go <url|kw> --snap` | `snaptab --attach tabs` | `snap [--detail minimal|summary|full] [--viewport-only] [--only inputs|buttons|links] [--match <re>] [--diff] [--since <seq>] [--all]` (pierces closed Shadow DOM + OOPIFs, F6-F8 occlusion, key-anchored TOON diffs)
- **Extract / act / verify**: `grep <pat>` | `forms` | `tables` | `fetch <url>` | `shadow-apis` | `shadow-replay <key>` | `vision-crop` | `upload <file>` | `dismiss-cookies` | `click <ref> --settle --diff [--cache-as <intent>]` | `fill <ref> "<txt>" --settle --diff [--cache-as <intent>]` | `replay <intent>` (4-shape PIC self-healing) | `assert [--url-contains <s>] [--text-contains <s>] [--exists <sel>]`
- **Batch / Trace-JIT macros / MCP**: `snaptab --attach run --file steps.json` (supports `app.*`) | `snaptab macro save|run|list` (Trace-JIT when `intent`/`assert` present) | `snaptab mcp` (5-tool stdio server)
- **Windows desktop (.NET 10 UIA, 0 screenshots)**: `snaptab app installed [--match <kw>]` (prefer `[cli]`) | `app windows` | `app snap [win] [--diff]` | `app click|fill|keys|clipboard-secret` | `app autostart`
- **Health / help**: `snaptab doctor` | `snaptab <cmd> --help`

Rules: prefer `grep`/`forms`/`--diff`/`--settle`; never screenshot unless asked; never stop the bridge unless asked; halt on CAPTCHAs/human-verification gates.
