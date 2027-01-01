# Changelog

## 1.2.0 — 2027-01-02

- **Compact CLI Output & Actionable Failure Diagnostics (`src/snaptab/cli.py`)**:
  - Added compact default formatting for `form-fill` (234 → 12 local est. tokens, −94.9%), `find` (60 → 16, −73.3%), `dismiss-cookies` (31 → 11, −64.5%), and `replay` (33 → 19 warm / 30 → 16 stale, −42.4% / −46.7%) while preserving `--json` verbatim and preserving `--snap`/`--diff` post-action output on `form-fill` and `replay`.
  - Replaced generic `ERROR: unknown error` on `form-fill` failures with compact structured diagnostics (`ERROR [FORM_FILL]: filled=... not_found=... blocked=... mismatch=...`).
- **Single-Call Visibility-Aware Replay (`src/snaptab/cli.py`, `src/snaptab/daemon.py`, `src/snaptab/extension/background.js`)**:
  - `snaptab replay` now sends all cached `selector_candidates` in a single browser call instead of sequential 2.5 s timeouts.
  - Checks visibility and enabled state across frames and duplicate matches (stamping `data-st-cand-hit="1"` in MV3 so hidden duplicate `nth(0)` elements are skipped), returning fast `CACHE_MISS` when none match.
  - Verified **8.62× faster** stale-selector replay (`5,749.69 → 667.00 ms` median, n=30 interleaved) and **8.61× faster** hidden-first replay (`5,716.89 → 664.12 ms`, n=10).
- **Smart `go` Tab Routing & Context Protection (`src/snaptab/daemon.py`, `src/snaptab/extension/background.js`, `src/snaptab/cli.py`)**:
  - Canonical URL matching normalizes `www.`, default ports, trailing slashes, and exact tracking parameters (`utm_*`, `fbclid`, `gclid`, `dclid`, `msclkid`, `mc_cid`, `mc_eid`, `ref`, `si`) while preserving meaningful params (`ref_id`, `reference`, `refresh`) and SPA hash routes (`#/...`).
  - Added `--keep` on `go` and `tab` (persisted in `chrome.storage.session` in MV3) and `--new-tab` on `go` (checked first, overriding both exact and same-site reuse).
  - Same-site reuse protects pinned and `--keep` tabs (including cross-site protection in the daemon) and prefers matching pathnames or site homepages over deep content pages. Verified live in Chromium MV3 (YouTube 2× search: `3 → 1` tab; canonical tracking URL: `2 → 1` tab).
- **Fast Closed-Shadow-DOM Gating & Resource Fixes (`src/snaptab/daemon.py`, `src/snaptab/dom.py`, `src/snaptab/extension/background.js`, `src/snaptab/config.py`)**:
  - Gated `_cdp_rescue_closed_shadow()` behind a lightweight `attachShadow({mode: 'closed'})` init hook on persistent contexts (always still active in CDP `--attach` mode), cutting 1,500-node Big DOM `snap` daemon op latency by **3.11×** (`187.69 → 60.37 ms` median, n=30 interleaved) and browser process-tree CPU by **−19.2%**.
  - Fixed `SnapRingBuffer` SQLite connection leak on Windows (`WinError 32`), fixed `waitForTabLoad` navigation race in `background.js`, added `SNAPTAB_STATE_DIR` env override in `config.py`, and isolated `ChildJobObject` verification in `tests/test_v08_phase1.py`.

## 1.1.0 — 2026-12-29

- **Native C CLI Shim & Warm `.NET 10` UIA Ops (`src/snaptab/shim/snaptab_shim.c`, `src/snaptab/uia_worker/Program.cs`)**: Added 167 KB native C shim (`~26 ms` cold start vs `~415 ms` Python CLI), warm `.NET 10` UIA actions, and push `SetWinEventHook` `#32770` OS dialog handoff (`[HANDOFF: UIA_DIALOG]`).
- **Block-Mode `form-fill`, Zero-Snap `find=`, Code Mode `eval-proc`, ProvDOM & VAC (`src/snaptab/dom.py`, `src/snaptab/daemon.py`, `src/snaptab/cli.py`)**: Added single-turn IBM 3270-style `form-fill --submit`, natural-language `find=` targeting with fail-closed margin and third-party taint checks, cached `eval-proc` procedures, and Out-of-Band Verifiable Action Cards (`--vac`).
- **CI Fixes (`b53a70e`)**: Tightened base64 IDPI regex boundary, eval result key handling, and CJK `estimate_tokens` assertion.

## 1.0.0 — 2026-12-28

- **Security, Native Messaging, & Policy Engine (`v0.8.0` milestone)**:
  - **Pinned MV3 Extension ID & Chrome Native Messaging Host (`src/snaptab/native_host.py`, `src/snaptab/setup_cmd.py`, `src/snaptab/bridge.py`)**: Embedded a fixed 2048-bit RSA `"key"` in `manifest.json` (`hoahpellelagommhpigdiijbhmekbiod`), registered `com.snaptab.bridge` across Chrome/Edge/Brave, and enforced pinned extension origin + mandatory auth token for non-browser WebSocket clients (`1008`).
  - **Windows NTFS Protected DACLs & Job Objects (`src/snaptab/win_security.py`)**: Atomic `write_protected_file()` with `SE_DACL_PROTECTED` (`USER_SID:F`, `SYSTEM:F`, zero inherited ACEs), `CREATE_BREAKAWAY_FROM_JOB` detached daemons, and `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` child containment.
  - **Declarative Policy Engine, NOCA Controls, & 4-Layer IDPI (`src/snaptab/policy.py`, `src/snaptab/security.py`)**: Cedar-style `forbid > approve > permit` PEP (`~/.snaptab/policy.json`, fail-closed on malformed JSON), `{{secret:NAME}}` substitution, `@<snap_id>:<ref>` `STALE_REF` guard, reconciliation WAL, exact-call single-use `SNAPTAB_APPROVAL_TOKEN` forwarding in `cli.py`, default-ON Spotlighting, PUA/BiDi/Unicode-tag stripping, and CaMeL `block_tainted_sinks`.
  - **KV-Cache Deterministic JSON Stdout**: Standardized `_dump_json()` (`sort_keys=True, separators=(",", ":")`) across `cli.py`, `daemon.py`, `bridge.py`, and `mcp_server.py`.
- **Native `.NET 10` UIA Worker, Tier-0 Slicers, & Resilient Search (`v0.8.5` milestone)**:
  - **Persistent `.NET 10` Windows UIA Worker (`src/snaptab/uia_worker/`, `src/snaptab/desktop.py`)**: Eliminates ~1,450 ms PowerShell CLR startup, dropping live Calculator `app snap` to **33.1–36.6 ms** (44×–48.8× faster) with `PerMonitorV2` DPI awareness, `UIA_IsPasswordPropertyId` redaction, and privacy-flagged `app clipboard-secret`.
  - **Tier-0 Byte-Slicer, Linear RSC Flight Parser, & Bloom Filter (`src/snaptab/web.py`, `src/snaptab/bloom.py`)**: Sub-millisecond `__NEXT_DATA__` byte-slicing (`0.67 ms` on 557 KB), linear `self.__next_f` App Router assembly (`0.98 ms`), and `17.55 KiB` optimal Burton Bloom filter.
  - **3-Tier Resilient Multi-Provider Web Search (`src/snaptab/web.py`)**: Commercial API keys → optional local SearXNG (`SNAPTAB_SEARXNG_URL`) → parallel keyless metasearch (`exa-free`, `ddg-html`, `ddg-lite`, `mojeek`, `wikipedia`) with URL dedup and `unresponsive_engines`.
- **Deep Perception, SQLite WAL Ring, TOON Diff, & 4-Shape PIC (`v0.9.0` milestone)**:
  - **Closed Shadow DOM, Cross-Origin OOPIFs, Clickable `<div>`, & F6–F8 Occlusion (`src/snaptab/dom.py`, `src/snaptab/daemon.py`, `src/snaptab/extension/background.js`)**: `chrome.dom.openOrClosedShadowRoot` in MV3, bounded CDP `DOM.getDocument(pierce=true)` `n<backendNodeId>` rescue, OOPIF frame collection, differential `cursor:pointer` / React fiber clickable `<div>` detection, and multi-point shadow-piercing `elementsFromPoint` occlusion checks.
  - **SQLite WAL Ring Buffer & Key-Anchored TOON Structural Diffs (`src/snaptab/dom.py`)**: Persists 32-slot diff baselines across restarts, adds `SHIFT ±k`, `-removed`, 85% MDL auto-fallback, and script-aware UTF-8 `estimate_tokens()`.
  - **4-Shape PIC Action Cache & Trace-JIT Macro Runner (`src/snaptab/action_cache.py`, `src/snaptab/macros.py`, `src/snaptab/cli.py`)**: Stores up to 4 selector shapes per intent (zero-heal A/B variant absorption) and auto-engages `run_macro_trace_jit()` for `intent`/`assert` macros.
- **Shadow APIs, Stealth Escalation, Zero-Vision Canvas, & 5-Tool MCP (`v1.0.0` milestone)**:
  - **Tier-1 Shadow API Recorder & Replay (`src/snaptab/shadow_api.py`, `snaptab shadow-apis`, `snaptab shadow-replay`)**: Captures JSON/GraphQL routes, scrubs auth headers, and replays GET/POST/GraphQL over direct HTTP with live cookie hydration and IDPI sanitization.
  - **Stealth & `BLOCKED_ANTIBOT` (`src/snaptab/daemon.py`)**: Optional `SNAPTAB_STEALTH_ENGINE=patchright`, external `SNAPTAB_LIGHTPANDA_CDP`, `SNAPTAB_BLOCK_SW=1`, and immediate `BLOCKED_ANTIBOT` verdicts.
  - **Zero-Vision Canvas Recovery & `vision-crop` (`src/snaptab/dom.py`, `src/snaptab/daemon.py`)**: Google Docs SVG `aria-label` recovery, opt-in `SNAPTAB_CANVAS_HOOK=1`, and `<=1280px` `snaptab vision-crop`.
  - **Cross-Platform `PlatformAdapter` & Minimal 5-Tool MCP Server (`src/snaptab/desktop.py`, `src/snaptab/mcp_server.py`)**: `snaptab mcp` exposes `see`, `act`, `state`, `run`, `vision` in **532 schema tokens** (-96.1% vs. Playwright MCP).
  - **Clean Packaging & 59/59 Live Tests**: Isolates `.NET` intermediate `obj/` builds under `~/.snaptab/uia-worker-obj/` so wheels ship zero build binaries.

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
