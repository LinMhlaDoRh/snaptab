# Changelog

## 0.7.1 — 2026-12-28 *(supersedes retracted `v0.7.0`)*

- **Security Hardening**:
  - **Strict WebSocket `Origin` allowlist (`src/snaptab/bridge.py`)**: Rejects any non-empty WebSocket `Origin` that does not start with `chrome-extension://`, `extension://`, or `moz-extension://`, blocking `Origin: null` (sandboxed `<iframe>` CSWSH) and `file://` in addition to `http://`/`https://`.
- **Correctness & Reliability Fixes**:
  - **Deep `@ref` interaction across open Shadow DOM & same-origin `<iframe>`s (`src/snaptab/daemon.py`, `src/snaptab/extension/background.js`)**: `click`, `fill`, `type`, `inspect_target`, and `assert --exists` now resolve `@ref` and CSS targets inside open shadow roots and same-origin iframes (fixing timeouts / `Element not found` on pierced elements).
  - **Async cookie-banner verification (`src/snaptab/dom.py`, `src/snaptab/extension/background.js`)**: `dismiss-cookies` now awaits bounded visibility polling (~210 ms) after clicking and strictly verifies `!isVisible(el)` on both cached and discovery paths (never falsely reporting `dismissed: true`).
  - **Port-isolated action cache (`src/snaptab/action_cache.py`)**: Keys and host fallbacks preserve `host:port` (`netloc`) so different local apps on `127.0.0.1:<port>` never collide.
  - **Consistent `read` TTL cache keys & loud search errors (`src/snaptab/cli.py`, `src/snaptab/web.py`)**: Normalized trailing slashes on `read` TTL cache keys, added optional `EXA_API_KEY` header support, preserved underlying HTTP errors when Jina fallback fails, and made native search channel failures fail loudly instead of silently falling back to web search.
  - **UIA `CacheRequest` on `app click`/`fill` (`src/snaptab/desktop.py`)**: Upgraded `DesktopController._interact()` to use `CacheRequest` + `IsOffscreen=false` + `AutomationIdProperty` queries.
  - **Full option parity & zero-mock bridge integration tests**: Forwarded `detail`/`all`/`viewport_only` across `open --snap`, `go --snap`, and post-action snaps; replaced the monkeypatched bridge test with a real TCP/WebSocket `run` test and isolated `--profile` per Playwright integration test (`33/33` passing).
- **Features Included from 0.7**:
  - **Automatic Self-Healing Action Cache (`src/snaptab/action_cache.py`)**: `--cache-as <intent>`, `snaptab replay <intent>` (0-token warm replay + automatic self-healing on DOM drift), and `snaptab cache list|clear`.
  - **Windows UIA `CacheRequest` + Cached Interop DLL (`src/snaptab/desktop.py`)**: Pre-compiled `~/.snaptab/SnapTabWin32_v1.dll` + batched UIA property caching (~124–134 ms Calculator tree walk).
  - **Per-Domain Cookie Banner Dismissal (`snaptab dismiss-cookies`)**: Prefers `Reject All`, verifies removal, and caches durable selectors per domain.
  - **Expanded Live Ability Benchmarks (`benchmarks/run_benchmarks.py`)**: End-to-end token & latency measurements for browser search, new-tab search, tab reuse, Windows desktop traversal, and action-cache replay/self-heal.

## 0.6.0 — 2026-12-28

- **Security & QA Hardening**:
  - **Localhost CSRF & CSWSH protection**: All local HTTP daemons (`19223`, `19225`, `19227`) now require a per-user `X-SnapTab-Token` (`~/.snaptab/auth.token`) and `Content-Type: application/json`, and reject cross-origin (`Origin`) HTTP and web-origin WebSocket (`19226`) requests.
  - **Strict anti-bot & fail-loud guarantees**: Browser-rendered `read` fallbacks run `is_antibot_text` and halt with `EXIT=1` on Cloudflare/CAPTCHA gates; YouTube `--subtitles` fails loudly when `yt-dlp` or subtitle tracks are unavailable; Exa rate-limit errors and DuckDuckGo bot walls fail loudly instead of returning fake `EXIT=0` results.
  - **IDPI sanitization**: Strips zero-width Unicode spoofing characters and redacts prompt-injection directives (`[REDACTED_PROMPT_INJECTION]`) on extracted web/page text (plus optional `SNAPTAB_UNTRUSTED_FENCE=1`).
- **Next-Gen Token & Compatibility Upgrades**:
  - **Tier-0 SSR hydration & JSON-LD + `ETag`/`304 Not Modified` caching**: Automatically extracts `__NEXT_DATA__`, `__NUXT__`, `__APOLLO_STATE__`, `__INITIAL_STATE__`, and `application/ld+json` and caches HTTP validators for zero-body `304` revalidation.
  - **3-level progressive disclosure (`snap --detail minimal|summary|full`)**, viewport overflow counter (`+N more controls below; scroll to reveal`), and semantic `data-testid`/`id`/class fallback labels for unlabeled enterprise controls.
  - **Quake-III 32-slot ring-buffer deltas (`snap --since <seq>`) & 64-bit SimHash loop breaker** (`[LOOP WARNING]` when consecutive actions leave page state unchanged).
  - **RoadRunner / DEPTA repeating-card TOON folding**: Folds ≥3 isomorphic sibling cards into compact read-only TOON tables while preserving per-card metadata.
  - **Universal DOM piercing & autonomy**: Open Shadow DOM + same-origin iframe piercing, MV3 `chrome.storage.session` tab persistence, zero-vision Flutter Web `Enable accessibility` auto-clicker, opportunistic W3C WebMCP (`navigator.modelContext`) probe, and deterministic `snaptab assert` (`--url-contains`, `--text-contains`, `--exists`).
  - **Windows UIA parity**: Persisted `app snap --diff` baselines in direct mode, accurate `total_found` counts, repeated-item collapsing, and `--all` flag.
- **Verified Benchmarks & Real Integration Suite**:
  - Added reproducible live benchmark suite (`benchmarks/run_benchmarks.py`) showing **95.9%–99.99% token reduction** on live Hacker News, Wikipedia, and GitHub pages.
  - Added real integration tests (`tests/test_integration.py`, 30/30 passing) and `node --check` JS validation in CI.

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
