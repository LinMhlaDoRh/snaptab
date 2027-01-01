<h1 align="center">⚡ SnapTab</h1>

<p align="center">
  <strong>Near-zero-token browser, web, and Windows desktop CLI for AI agents.</strong><br/>
  Control live Chrome, Edge, and Brave tabs, read & search the web with 0 browser RAM, and automate native Windows apps —<br/>
  <strong>no screenshots, no CDP prompts, no automation banners.</strong>
</p>

<p align="center">
  <a href="https://github.com/LinMhlaDoRh/snaptab/releases"><img src="https://img.shields.io/badge/release-v1.2.0-111827?style=flat-square" alt="Release v1.2.0"></a>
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
| **SnapTab `v1.2.0`** | **~12–450 tokens** *(12 tok 8-field `form-fill`; 16 tok `find` / `replay`; 532-tok 5-tool MCP)* | **Yes (Chrome, Edge, Brave)** | **Yes (`.NET 10` UIA + `SetWinEventHook`, 718 ms 6-step)** | **None (Pinned MV3 + Native Messaging + 26 ms C Shim)** |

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

### 2. `v1.2.0` Verified Interleaved Benchmarks (BEFORE `v1.1.0` vs. AFTER `v1.2.0`)

Measured with alternating BEFORE/AFTER repetitions on identical local fixtures with semantic DOM verification (token counts are local `snaptab.dom.estimate_tokens` estimates, not provider-reported LLM tokens):

| Scenario (Interleaved Reps) | `v1.1.0` (BEFORE) | `v1.2.0` (AFTER) | Gain |
|---|---|---|---|
| **Big DOM `snap` daemon op** (1,500 nodes, n=30) | 187.69 ms median (P95 217.52 ms) | **60.37 ms median** (P95 73.80 ms) | **3.11× faster (−67.8%)** |
| **`replay` stale first 2 selectors** (n=30) | 5,749.69 ms · 30 est. tok | **667.00 ms · 16 est. tok** | **8.62× faster · −46.7% tok** |
| **`replay` hidden first selector** (n=10) | 5,716.89 ms · 29 est. tok | **664.12 ms · 16 est. tok** | **8.61× faster · −44.8% tok** |
| **`form-fill` 8 fields CLI** (n=30) | 234 est. tok (904 chars) | **12 est. tok** (50 chars) | **−94.9% local est. tok** |
| **`find` / `dismiss-cookies` CLI** (n=15 each) | 60 / 31 est. tok | **16 / 11 est. tok** | **−73.3% / −64.5% tok** |
| **Live Chromium MV3 `go` repeat search** (2× search) | 3 tabs (2 duplicates created) | **1 tab** (0 duplicates; `--keep`/`--new-tab` honored) | **−66.7% tabs** |
| **Browser process-tree CPU / RSS** (full benchmark) | 65.08 s CPU · 589.93 MB RSS | **52.61 s CPU · 563.08 MB RSS** | **−19.2% CPU · −4.6% RSS** |

### 3. `v1.1.0` Speed & Round-Trip Elimination (Live Before vs. After)

| Live Benchmark (Same Machine, Zero Mocks) | Before (`v1.0.0`) | After (`v1.1.0`) | Gain |
|---|---|---|---|
| **CLI Cold-Start (`--version`)** | 414.7 ms (Python CLI) | **26.3 ms** (`snaptab-shim.exe`, 167 KB C binary) | **15.8× faster** |
| **6-Step Windows Calculator Workflow** (`installed`→`launch`→`windows`→`snap`→`snap --diff`→`close`) | 13,856.6 ms (PowerShell hops) | **717.8 ms** (Native C Shim + Warm `.NET 10` UIA) | **19.3× faster** (`app close`: **64.3×**, `app windows`: **42.8×**) |
| **8-Field Web Form Fill + Submit** | 8,331.1 ms · 132 tok (10 sequential calls) | **94.5 ms · 16 tok** (1-turn IBM 3270 `form-fill --submit`) | **88.1× faster · -87.9% tokens** |
| **Zero-Snap Natural Click** (`click "find=btn:Submit Order"`) | 2 turns (`snap` + `click`) | **345.3 ms · 32 tok** (1 call, 0 prior `snap`) | **1 LLM turn eliminated** |
| **Real `#32770` OS Dialog Handoff** | Manual recovery turns | **Push `SetWinEventHook` → `[HANDOFF: UIA_DIALOG]` (`@dN`)** | **Live-verified on Win32 `#32770`** |

### 4. End-to-End Ability Workflows (Total Tokens Across All Steps)

| Live Workflow | Steps Executed | Total Tokens | Wall Time |
|---|---|---|---|
| **Search on a browser** (Wikipedia) | `open` (17) → `snap --only inputs` (40) → `fill --submit --settle` (12) → `grep` (141) | **210 tok** | 4.2 s |
| **Open a new tab & search** (Hacker News) | `newtab` (18) → `snap --detail minimal` (15) → `grep` (61) | **94 tok** | 2.6 s |
| **Reuse an already-opened tab** | `tabs` (27) → `go wikipedia --snap` (133) → `snap --diff` (35) | **195 tok** | 2.1 s |
| **Windows desktop `.NET 10` UIA snap** (Calculator) | Persistent `.NET 10` worker (`CacheRequest`, `PerMonitorV2` DPI) vs. v0.7.1 PowerShell CLR | **159 tok** *(0 screenshots)* | **33.1–36.6 ms** *(44×–48.8× faster than 1,614 ms)* |
| **Tier-0 byte-slicer & RSC Flight** (557 KB pages) | `__NEXT_DATA__` byte-slicer (**0.67 ms**) · Next.js App Router `self.__next_f` linear parser (**0.98 ms**) | **48 tok** (TTL) | **0.67–0.98 ms** |
| **Minimal 5-tool MCP server** (`snaptab mcp`) | `see`, `act`, `state`, `run`, `vision` over JSON-RPC 2.0 stdio | **532 schema tok** *(-96.1% vs. Playwright MCP)* | <5 ms dispatch |
| **Action Cache 4-shape PIC + Trace-JIT** | Cold `snap`+`click --cache-as` (61 tok) → Warm `replay` (**32 tok**, 0 heals across A/B variants) | **32–36 tok** | 0.58 s (warm) |
| **TOON 25-card grid folding** | 25 product cards: 3,430 raw HTML chars (~858 tok) → 1,837 chars (~460 tok, **-46.4%**) + key-anchored `SHIFT` diffs | **460 tok** | 0.35 s |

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

1. **Tier-0 Zero-Browser Web & Platform Engine (`read` / `search`)** — Native readers and 3-tier resilient search (optional commercial APIs → optional local SearXNG → parallel keyless metasearch) across **GitHub**, **YouTube** (`--subtitles` VTT deduplication via `yt-dlp`), **Hacker News**, **Wikipedia**, **ArXiv**, **StackOverflow**, **V2EX**, **Reddit**, and the **general web**. Includes sub-millisecond **`__NEXT_DATA__` byte-slicing**, linear **Next.js App Router `self.__next_f` RSC Flight** assembly, **`ETag` / `304 Not Modified`** caching, and a `17.55 KiB` Bloom filter tracker screen.
2. **Tier-1 Zero-DOM Shadow APIs (`shadow-apis` / `shadow-replay`)** — Automatically records JSON and GraphQL exchanges during browsing, scrubs auth/cookie headers to `{{session:domain}}`, and replays GET/POST/GraphQL endpoints directly over HTTP with live cookie hydration and IDPI sanitization.
3. **Zero-Prompt Live Browser Bridge (`go` / `--attach` / `fetch`)** — Drives your already-open Chrome, Edge, or Brave tabs via a **pinned-ID MV3 extension** (`hoahpellelagommhpigdiijbhmekbiod`) with **Chrome Native Messaging (`com.snaptab.bridge`)** bootstrap and loopback WebSocket fallback. Features:
   - **Deep DOM perception**: Pierces **closed Shadow DOM** (`chrome.dom.openOrClosedShadowRoot` in MV3 + CDP `DOM.getDocument(pierce=true)` `n<backendNodeId>` rescue in Playwright), **cross-origin OOPIFs**, hybrid clickable `<div>`/`<span>` (differential `cursor:pointer` / React fiber), and **F6–F8 multi-point geometric occlusion** filtering.
   - **Persistent SQLite WAL 32-slot ring buffer** (`--since <seq>`), **key-anchored TOON structural diffing** (`SHIFT ±k`, `-removed`, 85% MDL auto-fallback), and **64-bit SimHash loop detection**.
   - **Zero-vision Canvas recovery** (Flutter Web accessibility, Google Docs SVG `aria-label`, optional `SNAPTAB_CANVAS_HOOK=1`) + **`vision-crop`** (`<=1280px` dirty-region PNG capture).
4. **4-Shape PIC Action Cache & Trace-JIT Macros (`--cache-as`, `replay`, `macro`, `dismiss-cookies`)** — 4-shape Polymorphic Inline Cache absorbs A/B DOM variants with zero heals, `macro run` engages the Trace-JIT runner automatically when steps declare `intent` or `assert` guards, and `dismiss-cookies` verifies removal per domain.
5. **Persistent `.NET 10` Windows Desktop UIA (`app`)** — Eliminates ~1,450 ms PowerShell CLR startup with a warm `.NET 10` UIA worker (~33 ms `app snap`), `PerMonitorV2` DPI normalization, `UIA_IsPasswordPropertyId` redaction, privacy-flagged `app clipboard-secret`, and cross-platform `PlatformAdapter` hooks.
6. **Minimal 5-Tool MCP Server (`snaptab mcp`)** — Exposes `see`, `act`, `state`, `run`, and `vision` over JSON-RPC 2.0 stdio in **532 schema tokens** (-96.1% vs. Playwright MCP).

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
snaptab go github --snap                              # Reuse open GitHub tab (canonical/same-site) + snap
snaptab go https://youtube.com/results?search_query=py --keep   # Protect tab from future same-site reuse
snaptab go https://github.com --new-tab               # Force a genuinely new tab (skip exact & same-site reuse)
snaptab --attach tab 0 --keep                         # Switch to tab 0 and protect it from reuse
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
snaptab --attach form-fill '{"email":"a@b.com"}' --submit --snap  # 1-turn block form fill + compact output
snaptab --attach find "btn:Submit Order"              # Zero-snap natural target resolution
snaptab --attach fill 1 "Deploy v2" --settle --diff   # Fill + MutationObserver settle + DOM diff
snaptab --attach click 4 --diff --cache-as checkout   # Click + record durable selectors for 0-token replay
snaptab --attach replay checkout                      # Single-call visibility-aware replay (fast CACHE_MISS self-heal)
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
snaptab app clipboard-secret "my-token"               # Privacy-flagged clipboard copy (excluded from Win+V / Cloud)
snaptab app autostart                                 # Auto-start desktop UIA daemon silently on login
```

### Shadow APIs, Canvas Vision Crop, & Minimal 5-Tool MCP

```bash
snaptab shadow-apis --domain example.com              # List captured JSON/GraphQL Shadow API recipes
snaptab shadow-replay GetOrders                       # Replay captured endpoint directly over HTTP (0-DOM)
snaptab vision-crop --selector canvas --max-edge 1280 # <=1280px cropped PNG + zero-vision canvas text
snaptab mcp                                           # Run minimal 5-tool MCP server over stdio (532 schema tok)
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

- **Pinned Extension & Native Messaging**: The bundled MV3 extension embeds a fixed 2048-bit RSA `"key"` (`hoahpellelagommhpigdiijbhmekbiod`), bootstraps automatically over **Chrome Native Messaging** (`com.snaptab.bridge`), and rejects unpinned `chrome-extension://` origins or unauthenticated non-browser WebSocket clients (`1008`).
- **Windows NTFS Protected DACLs & Job Objects**: `~/.snaptab/auth.token` is written atomically with a `SE_DACL_PROTECTED` Win32 ACL (`USER_SID:F`, `SYSTEM:F`, zero inherited ACEs). Daemons use `CREATE_BREAKAWAY_FROM_JOB` and `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` so child browser processes never orphan.
- **Declarative Policy Engine & NOCA Controls**: Optional `~/.snaptab/policy.json` (`forbid > approve > permit`), `{{secret:NAME}}` dispatch-time substitution, observation-bound `@<snap_id>:<ref>` (`STALE_REF`), reconciliation WAL (`~/.snaptab/action_wal.jsonl`), and exact-call single-use `SNAPTAB_APPROVAL_TOKEN` enforcement.
- **4-Layer IDPI & Anti-Bot Hygiene**: Strips zero-width/BiDi/Unicode Tag/PUA characters, redacts prompt-injection directives, wraps untrusted web text in default-ON Spotlighting delimiters (`SNAPTAB_UNTRUSTED_FENCE=0` to disable), supports CaMeL `block_tainted_sinks`, and halts immediately with `BLOCKED_ANTIBOT` on CAPTCHA/Cloudflare walls.
- See [SECURITY.md](SECURITY.md) for the full security policy.

---

## Development & Testing

```bash
# Install editable with dev dependencies
uv pip install -e ".[dev]"

# Run syntax checks and the full unit + live integration test suite
node --check src/snaptab/extension/background.js
uv run --with pytest pytest -v

# Reproduce the live token & latency benchmarks
uv run python benchmarks/run_benchmarks.py
```

---

## License

[MIT](LICENSE)
