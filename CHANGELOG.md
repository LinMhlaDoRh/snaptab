# Changelog

## 0.3.0 — 2026-12-18

- **Built-in Zero-Browser Web & Platform Engine (`src/snaptab/web.py`)**: Native compact `read` and `search` across GitHub (`gh`/REST), YouTube (`yt-dlp` metadata + deduplicated `--subtitles` + oEmbed fallback), Hacker News, Wikipedia, ArXiv, StackOverflow, V2EX, Reddit, and the general web (direct clean HTML extractor + Jina Reader + Exa free search + DuckDuckGo fallback), with `--grep` line filtering and strict anti-bot/CAPTCHA halt detection. No external `agent-reach` install required.
- **Smart Tab-First Router (`snaptab go`) & In-Tab Authenticated `fetch()`**: `snaptab go <url|keyword> --snap` automatically checks your open Chrome/Edge/Brave tabs via SnapTab Bridge first and reuses an existing matching tab (or opens a new tab in your real browser), while `snaptab fetch` runs authenticated in-page `fetch()` requests using your live session cookies.
- **Zero-Screenshot Windows Desktop & Installed App Control (`snaptab app ...`)**: Native Windows UI Automation (UIA) accessibility tree `[ref]` snapshots + `--diff`, direct `Invoke`/`Value`/`Toggle`/`Select` actions (no mouse movement required), keyboard shortcuts (`keys`), window `focus`/`launch`/`close`, installed app & direct-CLI discovery (`installed`), and an optional user-session HTTP daemon (`127.0.0.1:19227`) for sandboxed AI agents.
- **Unified Mixed Browser + Desktop Macros**: `snaptab run` and `snaptab macro` now support combining browser steps and `app.*` desktop steps in a single batch or reusable macro.

## 0.2.0 — 2026-12-18

- **Manifest V3 SnapTab Bridge extension (`--attach`)**: Zero CDP prompts, zero automation banners, automatic tab-switch tracking (`chrome.tabs.onActivated`), Chrome/Edge/Brave multi-browser targeting (`--browser`), `wait --selector`, and `screenshot` capture.
- **Near-zero-token primitives**:
  - `grep <pattern>` for in-browser line search
  - `snap --only inputs|buttons|links`, `snap --match <regex>`, and `snap --diff`
  - `--diff` and `--snap` directly on `click`, `fill`, `type`, `select`, `press`, and `tab`
  - Structured `forms` and `tables` extractors
  - Reusable parameterized `macro` workflows (`save`, `run --var`, `list`, `show`, `delete`)
- **Fast CLI startup**: Zero third-party top-level imports in `cli.py` (~500 ms cold startup).
- **One-command setup**: `snaptab setup` unpacks the bundled extension and installs global `SKILL.md` for AI coding agents.
- **Optional Agent Reach bridge**: Unified `read`, `search`, `reach`, and `doctor` across 14 platforms with timeout handling and public-web fallback.
