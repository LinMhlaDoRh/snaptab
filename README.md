<h1 align="center">⚡ SnapTab</h1>

<p align="center">
  <strong>Near-zero-token browser, web, and Windows desktop CLI for AI agents.</strong><br/>
  Control live Chrome, Edge, and Brave tabs, read & search the web with 0 browser RAM, and automate native Windows apps —<br/>
  <strong>no screenshots, no CDP prompts, no automation banners.</strong>
</p>

<p align="center">
  <a href="https://github.com/LinMhlaDoRh/snaptab/releases"><img src="https://img.shields.io/badge/release-v0.7.1-111827?style=flat-square" alt="Release v0.7.1"></a>
  <a href="https://github.com/LinMhlaDoRh/snaptab/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/LinMhlaDoRh/snaptab/ci.yml?branch=main&style=flat-square&label=CI" alt="CI Status"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.10+-2563eb?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-16a34a?style=flat-square" alt="MIT License"></a>
</p>

<p align="center">
  <sub>Works with <strong>Claude Code</strong> · <strong>Codex</strong> · <strong>Cursor</strong> · <strong>Antigravity</strong> · <strong>Gemini CLI</strong> · <strong>GitHub Copilot</strong></sub>
</p>

<p align="center">
  <a href="#quick-start">Quick Start</a> ·
  <a href="#how-it-works">How It Works</a> ·
  <a href="#benchmarks">Benchmarks</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#command-reference">Commands</a> ·
  <a href="#security--privacy">Security</a> ·
  <a href="docs/troubleshooting.md">Troubleshooting</a>
</p>

---

## Why SnapTab?

Most AI browser tools burn thousands of tokens per step on full-page screenshots or bloated MCP tool schemas—and still lock agents into a fresh, logged-out headless browser.

**SnapTab** is a single, lightweight CLI that routes every task through the lowest-cost layer possible:

| Approach | Typical Cost (10-Step Task) | Live Logged-In Tabs | Native Desktop Apps | Prompts / Banners |
|---|---|---|---|---|
| Vision / Screenshot Loops | ~18,000–32,000 tokens | Rarely | Fragile pixels | Automation bar |
| Full-Surface Browser MCP (25–75 tools) | ~5,000–17,000+ tokens | Rarely | Separate server | CDP prompt / bar |
| Raw CDP (`chrome://inspect`) | ~3,000–8,000 tokens | Yes | No | Re-prompts `"Allow remote debugging?"` |
| **SnapTab `v0.7.1`** | **~120–450 tokens** *(~0–35 via `replay` / `macro`)* | **Yes (Chrome, Edge, Brave)** | **Yes (Windows UIA tree)** | **None (MV3 extension bridge)** |

---

## How It Works

Instead of dumping megabytes of HTML or screenshots into your LLM context, SnapTab returns compact `@ref` snapshots, lossless ring-buffer diffs, and 0-token self-healing replays:

```text
# 1. Reuse your already-open GitHub tab and inspect interactive controls (~35 tokens)
$ snaptab go github --snap
[reused]
LinMhlaDoRh/snaptab | github.com/LinMhlaDoRh/snaptab | 4/92 #1
[1] in "Search or jump to…"
[2] a "Issues"
[3] a "Pull requests"
[4] btn "Code"

# 2. Act by @ref, receive only the DOM delta, and cache durable selectors for future runs
$ snaptab --attach click 4 --diff --cache-as open-code-menu
DIFF +2 (unchanged=4 from #1) #2 | LinMhlaDoRh/snaptab | github.com/LinMhlaDoRh/snaptab
[5] in val="https://github.com/LinMhlaDoRh/snaptab.git"
[6] btn "Copy url to clipboard"

# 3. On any future visit, replay in 1 step with 0 snap tokens (auto-heals if the DOM changes)
$ snaptab --attach replay open-code-menu
```

---

## Quick Start

### Option 1 — Let Your AI Agent Install It (1 Prompt)

Paste this into Claude Code, Codex, Cursor, Antigravity, or Gemini CLI:

```text
Install SnapTab following https://raw.githubusercontent.com/LinMhlaDoRh/snaptab/main/docs/install.md
```

### Option 2 — Manual Install

```bash
uv tool install git+https://github.com/LinMhlaDoRh/snaptab.git
snaptab setup
```

`snaptab setup` unpacks the **SnapTab Bridge** MV3 extension to `~/.snaptab/extension`, installs the global `SKILL.md` for all major AI coding agents, and starts the local bridge daemon.

<details>
<summary><strong>One-time 10-second Chrome / Edge / Brave extension setup (for live logged-in tabs)</strong></summary>

1. Open `chrome://extensions` (or `edge://extensions` / `brave://extensions`).
2. Enable **Developer mode** (top-right).
3. Click **Load unpacked**, paste the exact `Extension folder:` path printed by `snaptab setup` (e.g. `C:\Users\<you>\.snaptab\extension` or `/Users/<you>/.snaptab/extension`), and click **Select Folder**.
   - *(Tip: Run `snaptab setup --open` to open the folder directly in Explorer/Finder.)*
4. Confirm the green **`ON`** badge appears on **SnapTab Bridge**, then verify with `snaptab --attach status`.

</details>

<details>
<summary><strong>Optional: Windows Desktop UIA daemon for sandboxed AI agents</strong></summary>

If your AI agent runs in a sandboxed terminal, run `snaptab app autostart` (or `snaptab app daemon`) once in a normal Windows PowerShell window. This exposes the authenticated local UIA bridge on `127.0.0.1:19227` so sandboxed chats can inspect and drive your authorized desktop windows with zero screenshots.

</details>

### Activating SnapTab in Any AI Chat

Include the **`snaptab`** keyword in your prompt so your agent chooses the SnapTab CLI over heavy built-in screenshot tools:

| Goal | Example Prompt |
|---|---|
| **Work in a logged-in tab** | `"Using snaptab, inspect my open Chrome tab and submit the form."` |
| **Target a specific browser** | `"Using snaptab on Edge, switch to my GitHub tab and summarize the latest PR."` |
| **Read any URL with 0 RAM** | `"Using snaptab, read https://arxiv.org/abs/2303.08774 and extract the main result."` |
| **Control a Windows app** | `"Using snaptab, check my open Notepad window, append the summary, and press Ctrl+S."` |
| **Replay a cached workflow** | `"Using snaptab, replay my checkout action or run my site-search macro."` |

---

## Benchmarks

Every number below is measured live on real websites, live browser tabs, and live Windows UIA apps via [`benchmarks/run_benchmarks.py`](benchmarks/run_benchmarks.py) (reproduce anytime with `uv run python benchmarks/run_benchmarks.py`; token estimates use `~chars / 4`).

### 1. Single-Page Token Compression vs. Raw HTML

| Live Target | Raw HTML | `snap --detail minimal` | `snap --viewport-only` | `snap --since <seq>` (Delta) |
|---|---|---|---|---|
| **Hacker News** (`news.ycombinator.com`) | 32,742 chars (~8,186 tok) | **60 chars (~15 tok, -99.82%)** · 385 ms | **1,349 chars (~338 tok, -95.87%)** · 308 ms | **115 chars (~29 tok, -99.65%)** · 477 ms |
| **Wikipedia** (`Python`) | 1,209,672 chars (~302,418 tok) | **1,153 chars (~289 tok, -99.90%)** · 309 ms | **1,658 chars (~415 tok, -99.86%)** · 357 ms | **178 chars (~45 tok, -99.99%)** · 529 ms |
| **GitHub** (`LinMhlaDoRh/snaptab`) | 350,555 chars (~87,639 tok) | **623 chars (~156 tok, -99.82%)** · 415 ms | **1,373 chars (~344 tok, -99.61%)** · 321 ms | **166 chars (~42 tok, -99.95%)** · 378 ms |

### 2. End-to-End Ability Workflows (Total Tokens Across All Steps)

| Live Workflow | Steps Executed | Total Tokens | Wall Time |
|---|---|---|---|
| **Search on a browser** (Wikipedia) | `open` (17) → `snap --only inputs` (40) → `fill --submit --settle` (12) → `grep` (141) | **210 tok** | 4.2 s |
| **Open a new tab & search** (Hacker News) | `newtab` (18) → `snap --detail minimal` (15) → `grep` (61) | **94 tok** | 2.6 s |
| **Reuse an already-opened tab** | `tabs` (27) → `go wikipedia --snap` (133) → `snap --diff` (35) | **195 tok** | 2.1 s |
| **Windows desktop open & traverse** (Calculator) | `installed` (6) → `launch` (13) → `windows` (414) → `snap` (159) → `snap --diff` (20) → `close` (15) | **627 tok** *(0 screenshots)* | 14.4 s |
| **Action Cache warm replay + self-heal** | Cold `snap`+`click --cache-as` (61 tok) → Warm `replay` (**32 tok**, -47.5%) → DOM redesign self-heal (**36 tok**, 0 LLM calls) | **32–36 tok** | 0.58 s (warm) |
| **Tier-0 zero-browser read + TTL / `304`** | ArXiv `read` (277 tok, 646 ms) → TTL hit (**48 tok**, 367 ms) · SSR `__NEXT_DATA__` (60 ms) → `ETag 304` (54 ms, 0 body bytes) | **48 tok** (TTL) | 0.05–0.37 s |
| **TOON 25-card grid folding** | 25 product cards: 3,430 raw HTML chars (~858 tok) → 1,837 chars (~460 tok, **-46.4%**) with per-card price/rating/stock | **460 tok** | 0.35 s |

---

## Architecture

```mermaid
flowchart LR
    A["AI Agent / Shell"] -->|read / search| W["Tier 0: Zero-Browser Web & Platform Engine (0 RAM)"]
    A -->|go / --attach / fetch| B["SnapTab Bridge (127.0.0.1:19225 / 19226)"]
    B <-->|Outbound WebSocket| C["SnapTab Bridge MV3 Extension"]
    C -->|chrome.tabs + chrome.scripting| D["Live Chrome / Edge / Brave Tabs"]
    A -->|app windows / snap / click / fill| U["Windows UIA Desktop Controller (127.0.0.1:19227)"]
    U -->|UIA CacheRequest Tree| N["Native Windows Apps & Dialogs"]
    A -->|Standalone Playwright| E["Persistent Browser Daemon (127.0.0.1:19223)"]
```

### Key Capabilities

1. **Tier-0 Zero-Browser Web & Platform Engine (`read` / `search`)** — Native Python stdlib readers and searchers for **GitHub**, **YouTube** (`--subtitles` VTT deduplication via `yt-dlp`, oEmbed fallback), **Hacker News**, **Wikipedia**, **ArXiv**, **StackOverflow**, **V2EX**, **Reddit**, and the **general web**. Includes automatic **SSR hydration & JSON-LD** extraction (`__NEXT_DATA__`, `__NUXT__`, `__APOLLO_STATE__`, `application/ld+json`), **`ETag` / `304 Not Modified`** conditional caching, 60-second TTL deduplication (`UNCHANGED #<hash>`), disk spill to `~/.snaptab/cache/`, and `--grep` line filtering.
2. **Zero-Prompt Live Browser Bridge (`go` / `--attach` / `fetch`)** — Drives your already-open Chrome, Edge, or Brave tabs via an outbound MV3 Service Worker (`chrome.tabs` + `chrome.scripting`, persisted across sleeps via `chrome.storage.session`). Features:
   - **3-level progressive disclosure**: `snap --detail minimal | summary | full`, `--viewport-only` with overflow counts, and semantic `data-testid`/`id`/class fallback labels.
   - **Deep DOM piercing**: Discovers and interacts with `@ref` elements inside **open Shadow DOM** and **same-origin `<iframe>`s** in both Playwright and MV3 extension modes.
   - **Quake-III 32-slot ring-buffer deltas (`--since <seq>`) & 64-bit SimHash loop breaker** (`[LOOP WARNING]` when consecutive actions leave page state unchanged).
   - **RoadRunner / DEPTA TOON card folding**: Collapses ≥3 isomorphic repeating cards into compact read-only TOON tables while preserving per-card metadata.
   - **Zero-vision Flutter Web accessibility activation** & opportunistic **W3C WebMCP (`navigator.modelContext`)** probe.
3. **Automatic Self-Healing Action Cache & Cookie Dismissal (`--cache-as`, `replay`, `dismiss-cookies`)** — Records durable selectors (`[data-testid]`, `#id`, `[name]`, `[aria-label]`, `[placeholder]`, `text=...`) keyed by `host[:port]` + normalized path (`/order/{id}`), replays recurring actions in 1 command without `snap`, automatically self-heals when selectors drift, and dismisses cookie banners (preferring `Reject All`) with async visibility verification.
4. **Zero-Screenshot Windows Desktop UIA (`app`)** — Walks native Windows UI Automation trees using pre-compiled Win32 interop (`~/.snaptab/SnapTabWin32_v1.dll`) and batched `CacheRequest` queries, returning the exact same `[ref]` + persisted `--diff` format and invoking controls via `InvokePattern` / `ValuePattern` / `TogglePattern`.
5. **Unified Batching, Assertions, & 0-Token Macros (`run` / `assert` / `macro`)** — Combine browser steps, deterministic `assert` post-conditions (`--url-contains`, `--text-contains`, `--exists`), and `app.*` desktop steps into a single JSON batch or parameterized `{{var}}` macro.

---

## Command Reference

### Zero-Browser Read & Search (0 Browser RAM)

```bash
snaptab read https://github.com/LinMhlaDoRh/snaptab
snaptab read https://www.youtube.com/watch?v=jNQXAC9IVRw --subtitles --grep "elephant"
snaptab read https://arxiv.org/abs/2303.08774 --max-chars 2000
snaptab search github "playwright" --limit 5
snaptab search hn "browser automation" --limit 5
snaptab search web "latest python release" --limit 5   # optional: set EXA_API_KEY for dedicated Exa quota
```

### Live Open Tabs & Compact DOM (`go` / `--attach` / `fetch`)

```bash
snaptab go github --snap                              # Reuse open GitHub tab (or open new tab) + snap
snaptab --attach tabs                                 # List open tabs (--full for untruncated URLs)
snaptab --attach --browser edge tabs                  # Target Edge when multiple browsers are open
snaptab --attach fetch /api/me.json                   # Authenticated in-tab fetch() reusing session cookies

snaptab --attach snap --detail minimal                # Landmark-only summary (~15–289 tokens)
snaptab --attach snap --viewport-only                 # Active viewport controls + overflow count
snaptab --attach snap --since 3                       # Lossless ring-buffer delta since snapshot #3
snaptab --attach snap --only inputs                   # Filter: inputs | buttons | links
snaptab --attach snap --match "save|submit"           # Regex/substring filter

snaptab --attach grep "invoice|total" --context 1     # In-browser line grep
snaptab --attach forms                                # Visible form fields + select options
snaptab --attach tables --max-rows 20                 # Compact pipe-delimited tables
snaptab --attach upload ./chart.png                   # CSP-safe file upload (no OS file picker)
```

### Actions, Self-Healing Replay, Assertions, & Cookie Dismissal

```bash
snaptab --attach dismiss-cookies                      # Dismiss cookie banner (prefers Reject All) & cache per domain
snaptab --attach fill 1 "Deploy v2" --settle --diff   # Fill + MutationObserver settle + DOM diff
snaptab --attach click 4 --diff --cache-as checkout   # Click + record durable selectors for 0-token replay
snaptab --attach replay checkout                      # 0-token warm replay (auto-heals if DOM changes)
snaptab cache list                                    # Inspect cached action intents
snaptab cache clear --intent checkout                 # Remove a cached intent
snaptab --attach assert --url-contains /done --text-contains "Saved" --timeout-ms 5000
```

### Zero-Screenshot Windows Desktop & Installed Apps (`app`)

```bash
snaptab app installed --match "code"                  # Discover 0-token CLIs ([cli]) & Start Menu apps ([app])
snaptab app windows                                   # List open & tray Windows desktop windows
snaptab app snap Notepad                              # Compact UIA [ref] snapshot (0 screenshots)
snaptab app fill 3 "Draft notes" --window Notepad     # Set text via UIA ValuePattern
snaptab app click 4 --window Notepad --diff           # Invoke button via UIA InvokePattern + diff
snaptab app keys "Ctrl+S" --window Notepad            # Send keyboard shortcut
snaptab app launch calc                               # Launch an installed app
snaptab app autostart                                 # Auto-start desktop UIA daemon silently on login
```

### Batching (`run`), 0-Token Macros (`macro`), & Diagnostics

```bash
# Mix browser steps and `app.*` desktop steps in a single command
echo '[{"op":"go","target":"github"},{"op":"grep","pattern":"Release"},{"op":"app.focus","window":"Notepad"}]' | snaptab --attach run

# Save a parameterized macro once, replay anytime with ~0 tokens
echo '[{"op":"fill","target":"1","text":"{{query}}","submit":true},{"op":"wait","ms":800},{"op":"text","max_chars":2500}]' | snaptab macro save site-search --desc "Search current site"
snaptab --attach macro run site-search --var query="snaptab"
snaptab macro list

# Unified health check
snaptab doctor
```

---

## Security & Privacy

- **Loopback-only authenticated daemons**: Local HTTP servers (`19223`, `19225`, `19227`) bind strictly to `127.0.0.1`, require a per-user `X-SnapTab-Token` (`~/.snaptab/auth.token`) + `Content-Type: application/json`, and reject cross-origin (`Origin`) HTTP requests.
- **Strict CSWSH protection**: The WebSocket bridge (`127.0.0.1:19226`) enforces an extension-only `Origin` allowlist (`chrome-extension://`, `extension://`, `moz-extension://`), rejecting `http://`, `https://`, `file://`, and `Origin: null` (sandboxed `<iframe>` attacks).
- **Password safety**: `<input type="password">` values are never echoed by `snap` or `forms` and are never persisted by `action_cache.json`.
- **Prompt-injection & anti-bot hygiene**: Zero-width spoofing characters and obvious indirect prompt-injection directives are sanitized on extracted web/page text (with optional `SNAPTAB_UNTRUSTED_FENCE=1`), and CAPTCHA/Cloudflare human-verification gates halt cleanly instead of being bypassed.
- See [SECURITY.md](SECURITY.md) for the full security policy.

---

## Development & Testing

```bash
# Install editable with dev dependencies
uv pip install -e ".[dev]"

# Run syntax checks and the full 33-test unit + live integration suite
node --check src/snaptab/extension/background.js
uv run --with pytest pytest -v

# Reproduce the live token & latency benchmarks
uv run python benchmarks/run_benchmarks.py
```

---

## License

[MIT](LICENSE)
