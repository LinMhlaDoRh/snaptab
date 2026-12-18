---
name: snaptab
description: >-
  Near-zero-token unified CLI & MV3 browser extension (`snaptab`) for controlling
  live Chrome, Edge, or Brave tabs (zero CDP prompts, zero screenshots), reading
  and searching the web/platforms natively without a browser, and operating
  installed Windows desktop apps via UI Automation accessibility trees.
---

# SnapTab — Near-Zero-Token Browser, Web & Desktop Control

`snaptab` is a fast, unified CLI (`snaptab` on `PATH`) built around a 4-tier token-saving pyramid:
1. **Built-In Zero-Browser Web & Platform Engine (`read` / `search`)** — reads & searches GitHub, YouTube (with `--subtitles`), Hacker News, Wikipedia, ArXiv, StackOverflow, V2EX, Reddit, and the general web directly via compact HTTP/API extraction with `--grep` filtering (0 browser RAM, no external `agent-reach` needed).
2. **Smart Tab-First Live Browser Control (`go`, `--attach`, `fetch`)** — connects via the **SnapTab Bridge** MV3 extension (`ws://127.0.0.1:19226`) to your **already-open Chrome, Edge, or Brave** tabs with **zero CDP prompts** and **zero automation banners**. `snaptab go <url|keyword> --snap` reuses an already-open tab in-place (preserving cookies/logins) or opens a new tab; `snaptab --attach fetch <path>` executes authenticated in-tab `fetch()` calls.
3. **Zero-Screenshot Desktop & Installed App Control (`app`)** — drives native Windows desktop apps (Explorer, Notepad, Office, VS Code, Slack, Spotify, native Save/Open dialogs) via Windows UI Automation (`[ref]` trees + `--diff` + direct UIA `Invoke`/`Value` patterns) and discovers installed direct 0-token CLIs (`snaptab app installed`).
4. **Unified Cross-App Batching & Zero-Token Macros (`run` / `macro`)** — chains browser + `app.*` desktop steps in 1 call and saves repeatable workflows as parameterized macros.

## Quick Decision Guide

| Goal | Command |
|---|---|
| Read any URL/repo/video/article with 0 browser RAM | `snaptab read <url> [--grep "<pat>"] [--subtitles]` |
| Zero-key web or platform search | `snaptab search [github\|youtube\|hn\|wiki\|arxiv\|so\|reddit] "<query>"` |
| Jump to an open tab or open URL in real browser | `snaptab go <url\|keyword> --snap` |
| List open Chrome/Edge/Brave tabs | `snaptab --attach tabs` (`--browser edge` if multiple open) |
| Authenticated in-tab API call (reuses cookies) | `snaptab --attach fetch <url-or-path> [--method POST --body '...']` |
| Search page text or extract forms/tables | `snaptab --attach grep "<pat>"` / `forms` / `tables` |
| Interact & return ONLY changed elements | `snaptab --attach click <ref> --diff` / `fill <ref> "<text>" --diff` |
| Upload a local file to any web page (CSP-safe, no OS file picker) | `snaptab --attach upload <local-file-path> [--target <ref\|selector>]` |
| List open Windows apps / installed apps & CLIs | `snaptab app windows` / `snaptab app installed [--match <kw>]` |
| Inspect & control any desktop app (no screenshots) | `snaptab app snap [win]` → `app click <ref> --diff` / `app fill <ref> "x"` / `app keys "Ctrl+S"` |
| Run mixed browser + desktop batch or macro | `snaptab --attach run --file steps.json` / `snaptab --attach macro run <name> --var k=v` |
| Check bridge, desktop UIA & web health | `snaptab doctor` |

## Setup Notes

- Run `snaptab setup` once to unpack `~/.snaptab/extension` and install global skills, then load unpacked in `chrome://extensions` (or `edge://extensions` / `brave://extensions`).
- For web file uploads in Chrome/Edge/Brave, use `snaptab --attach upload <file-path>` instead of opening the OS file picker — it runs in the extension's `ISOLATED` world (CSP-safe even on LinkedIn/GitHub) and works inside sandboxed agents with zero desktop daemon needed.
- For native Windows desktop app control from sandboxed AI agents, ask the user to run `snaptab app autostart` (or `snaptab app daemon`) once in a normal Windows PowerShell window (`127.0.0.1:19227`).
- Never take screenshots unless explicitly requested; never bypass CAPTCHAs, human-verification gates, or login walls.
