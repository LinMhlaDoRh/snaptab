# Changelog

## 0.5.0 — 2026-12-21

- **Zero-indirect-token-burn hardening & bug fixes**:
  - **Fixed `daemon.py` `upload --target` crash** (`_resolve_target` → `_resolve_locator`) and added full `--all` / `--settle` parity across `click`, `fill`, `type`, `press`, and `select`.
  - **Fixed `bridge.py` batch `run` & `macro` post-processing**: `run` now dispatches each step through `ExtensionBridge.dispatch()`, so `--diff`, repeated-item collapsing, and `screenshot` disk-saving (preventing raw base64 PNG dumps) work identically inside batches and macros.
  - **Fixed `MutationObserver` animation timeout** (inspired by `browser-use/jev-ultrafast`): Removed `attributes: true` from `pageSettle`/`SETTLE_JS` so CSS animations never stall `--settle`.
  - **Safe information-theoretic collapsing**: Preserves distinct 2–3 word choices (e.g. `"Sign in with Google / GitHub / Apple"`) while collapsing exact duplicates (`threshold=3`) and 5+ word feed patterns (`threshold=4`), and assigns every visible button a clickable `@ref` instead of silently dropping duplicates.
  - **Stale-`@ref` auto-healing & Unix Rule-of-Repair hints**: Caches element metadata in-page so React re-renders auto-heal stale refs in 0 extra turns, and gives clear repair hints when elements vanish.
  - **Data-Token cleanup**: Filters offscreen / `sr-only` skip-links (`Skip to main content`), maps `<div role="button">` → `btn`, drops duplicate `label === value`, and scopes `text`/`grep` to active modals.
  - **60-second zero-network TTL cache on `snaptab read`** (~12× faster repeat reads) and `--selector`-scoped `text` cache keys.
  - **Automatic extension hot-reload** on `snaptab setup` (`reload_extension` op) and safer PDF/error-page tab handling.

## 0.4.0 — 2026-12-19

- **~3× faster `--attach` commands**: Removed the unconditional `discover_cdp_url()` probe (`127.0.0.1:9333`) from the Extension Bridge hot path, cutting ~1,000 ms of Windows loopback stall from every `--attach` call.
- **Auto-modal scoping & repeated-item collapsing (`snap` / `forms`)**: Automatically scopes `snap` and `forms` to the active visible dialog/modal (`[modal]`, override with `--all`) and collapses repeated sibling feed/grid buttons (`(+N more: ...)`) for 40–80% fewer tokens.
- **BPE-optimal tags**: Dropped redundant `btn[button]` and `(listitem)`/`(generic)` noise in `snap` output (~20–30% fewer BPE tokens per line).
- **Smart DOM-settle (`--settle`)**: Uses a `MutationObserver` (150 ms idle, 3 s cap) on `click`, `fill`, `type`, `press`, and `select` instead of blind `--wait-ms` sleeps.
- **Cross-call deduplication & disk-spill cache (`src/snaptab/cache.py`)**: Repeat `read`/`text` calls on unchanged content return a ~13-token `UNCHANGED #<hash>` reference (override with `--full`), and large outputs spill cleanly to `~/.snaptab/cache/<hash>.txt`.
- **CSP-safe web file upload (`snaptab --attach upload <file>`) & Windows `snaptab app autostart`**: Upload files directly in the extension's `ISOLATED` world with no Windows file picker needed, and optionally auto-start the desktop UIA daemon on login.
- **Ultra-compact `SKILL.md` (~200 tokens)**: Cuts idle per-turn agent context overhead.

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
