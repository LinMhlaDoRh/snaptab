---
name: snaptab
description: >-
  Near-zero-token CLI & Manifest V3 browser extension (`snaptab`) for controlling
  live Chrome, Edge, or Brave tabs without CDP prompts or screenshots, driving a
  persistent headless browser, and optionally reading/searching 14 platforms via
  Agent Reach. Use when inspecting or interacting with open browser tabs, scraping
  JS-rendered pages, filling forms, extracting tables, or running repeatable macros.
---

# SnapTab — Near-Zero-Token Browser Control

`snaptab` is a fast, stdlib-only CLI (`snaptab` on `PATH`) combining:
1. **Live Tab Control (`--attach`)** — connects via the **SnapTab Bridge** MV3 extension (`ws://127.0.0.1:19226`) to your **already-open Chrome, Edge, or Brave** tabs with **zero CDP prompts** and **zero automation banners**, preserving all cookies and logins.
2. **In-Browser Token Compression** — compact `[ref]` snapshots, DOM diffing (`--diff`), in-browser `grep`, `snap --only/--match`, structured `forms` and `tables`, single-call batching (`run`), and zero-token saved `macro`s.
3. **Standalone Persistent Browser** — headless or `--headed` Chromium via Playwright.
4. **Optional Agent Reach Integration** — unified `read`, `search`, `reach`, and `doctor` across 14 platforms when `agent-reach` is installed.

## Quick Decision Guide

| Goal | Command |
|---|---|
| List open Chrome/Edge/Brave tabs | `snaptab --attach tabs` (`--browser edge` if multiple browsers open) |
| Switch to a live tab & inspect elements in 1 call | `snaptab --attach tab <idx\|keyword> --snap` |
| Find specific text without dumping full page | `snaptab --attach grep "<pattern>" [--context 1]` |
| Inspect only inputs, buttons, links, or matching items | `snaptab --attach snap --only inputs` / `snap --match "save"` |
| Extract form fields or tables | `snaptab --attach forms` / `snaptab --attach tables` |
| Interact & return ONLY changed elements | `snaptab --attach click <ref> --diff` / `fill <ref> "<text>" --diff` |
| Run a multi-step batch in 1 tool call | `echo '[...]' \| snaptab --attach run` |
| Save / replay a zero-token macro | `snaptab macro save <name> --file steps.json` → `snaptab --attach macro run <name> --var k=v` |
| Read or search a URL / platform (Agent Reach) | `snaptab read <url>` / `snaptab search [channel] "<query>"` |
| Check bridge, daemon & channel health | `snaptab doctor` |

## Live Tab Workflow (`--attach`)

```bash
snaptab --attach tabs
snaptab --attach tab github --snap
snaptab --attach snap --only inputs
snaptab --attach fill 1 "hello" --diff
snaptab --attach click 2 --diff
snaptab --attach grep "invoice|total" --context 1
```

If `--attach` reports the extension is not connected:
1. Run `snaptab setup` to unpack the extension to `~/.snaptab/extension`.
2. Open `chrome://extensions` (or `edge://extensions` / `brave://extensions`), enable **Developer mode**, and **Load unpacked** `~/.snaptab/extension`.
3. Do **not** run `snaptab --attach stop` after finishing a task unless the user explicitly asks to stop the bridge.

## Token-Saving Rules

- Prefer `grep`, `forms`, `tables`, and `snap --only/--match` over full `text` or full `snap`.
- Combine navigation + inspection (`tab <kw> --snap`, `open <url> --snap`) and actions + inspection (`click <ref> --diff`, `fill <ref> "x" --diff`).
- Batch consecutive actions with `run` or reusable `macro`s.
- Never take screenshots unless explicitly requested.
- Never bypass CAPTCHAs, human-verification gates, or login walls.
