<h1 align="center">⚡ SnapTab</h1>

<p align="center">
  <strong>Give any AI agent hands across your browser, the web, and Windows desktop — at ~98% fewer tokens.</strong><br/>
  Control your open Chrome, Edge, or Brave tabs, read & search sites with zero browser RAM, and operate installed Windows apps — zero screenshots, zero CDP prompts, zero automation banners.
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=for-the-badge" alt="MIT License"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.10+-green.svg?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.10+"></a>
  <a href="https://github.com/LinMhlaDoRh/snaptab/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/LinMhlaDoRh/snaptab/ci.yml?style=for-the-badge&label=CI" alt="CI Status"></a>
</p>

<p align="center">
  <sub>Works with <strong>Claude Code</strong> · <strong>Codex</strong> · <strong>Cursor</strong> · <strong>Antigravity</strong> · <strong>Gemini CLI</strong> · <strong>GitHub Copilot</strong></sub>
</p>

<p align="center">
  <a href="#quick-start">Quick Start</a> ·
  <a href="#how-to-activate-in-your-ai-agent">How to Activate</a> ·
  <a href="docs/install.md">Install Guide</a> ·
  <a href="#commands">Commands</a> ·
  <a href="docs/troubleshooting.md">Troubleshooting</a>
</p>

---

## Why SnapTab?

Most browser MCP servers and computer-use vision agents burn through your context window taking screenshots on every click — and still force you into a fresh, logged-out browser.

| Approach | Typical Cost (10-Step Task) | Live Logged-In Tabs | Native Desktop Apps | Prompts / Banners |
|---|---|---|---|---|
| Vision / Computer-Use Screenshot Loops | ~18,000–32,000 tokens | Rarely | Yes (fragile pixels) | Automation bar |
| Raw HTML / MCP Server (35+ Tool Schemas) | ~5,000–12,000 tokens | Rarely | Separate MCP server | CDP prompt / bar |
| Raw CDP (`chrome://inspect`) | ~3,000–8,000 tokens | Yes | No | Re-prompts `"Allow remote debugging?"` |
| **SnapTab v0.7** | **~120–450 tokens** *(~5–10 via `macro`)* | **Yes (Chrome, Edge, Brave)** | **Yes (Windows UIA tree)** | **None (MV3 extension bridge)** |

### See the Difference (~35 tokens instead of a 2,000-token screenshot)

```text
$ snaptab go github --snap
[reused]
LinMhlaDoRh/snaptab | github.com/LinMhlaDoRh/snaptab | 4/92
[1] in "Search or jump to…"
[2] a "Issues"
[3] a "Pull requests"
[4] btn "Code"

$ snaptab --attach click 4 --diff
DIFF +2 (unchanged=4) | LinMhlaDoRh/snaptab | github.com/LinMhlaDoRh/snaptab
[5] in val="https://github.com/LinMhlaDoRh/snaptab.git"
[6] btn "Copy url to clipboard"
```

### Live Verified Benchmarks (`v0.7.0`)

Measured live on real sites, live browser tabs, and live Windows UIA apps via [`benchmarks/run_benchmarks.py`](benchmarks/run_benchmarks.py) (reproduce anytime with `uv run python benchmarks/run_benchmarks.py`; token estimates use `~chars/4`):

#### 1. Single-Page Compression vs. Raw HTML

| Live Target | Raw HTML | `snap --detail minimal` | `snap --viewport-only` | `snap --since <seq>` (Delta) |
|---|---|---|---|---|
| **Hacker News** (`news.ycombinator.com`) | 32,742 chars (~8,186 tok) | **60 chars (~15 tok, -99.82%)** · 385 ms | **1,349 chars (~338 tok, -95.87%)** · 308 ms | **115 chars (~29 tok, -99.65%)** · 477 ms |
| **Wikipedia** (`Python`) | 1,209,672 chars (~302,418 tok) | **1,153 chars (~289 tok, -99.90%)** · 309 ms | **1,658 chars (~415 tok, -99.86%)** · 357 ms | **178 chars (~45 tok, -99.99%)** · 529 ms |
| **GitHub** (`LinMhlaDoRh/snaptab`) | 350,555 chars (~87,639 tok) | **623 chars (~156 tok, -99.82%)** · 415 ms | **1,373 chars (~344 tok, -99.61%)** · 321 ms | **166 chars (~42 tok, -99.95%)** · 378 ms |

#### 2. End-to-End Ability Workflows (Total Tokens Across Every Step)

| Live Workflow | Steps Executed | Total Tokens Used | Total Wall Time |
|---|---|---|---|
| **Search on a browser** (Wikipedia) | `open` (17) → `snap --only inputs` (40) → `fill --submit --settle` (12) → `grep` (141) | **210 tok** | 4.2 s |
| **Open a new tab & search** (Hacker News) | `newtab` (18) → `snap --detail minimal` (15) → `grep` (61) | **94 tok** | 2.6 s |
| **Reuse an already-opened tab** | `tabs` (27) → `go wikipedia --snap` (133) → `snap --diff` (35) | **195 tok** | 2.1 s |
| **Desktop open & traverse** (Windows Calculator) | `installed` (6) → `launch` (13) → `windows` (414) → `snap` (159) → `snap --diff` (20) → `close` (15) | **627 tok** *(0 screenshots)* | 14.4 s |
| **Action Cache warm replay + self-heal** | Cold `snap`+`click --cache-as` (**61 tok**) → Warm `replay` (**32 tok**, -47.5%) → DOM redesign self-heal `replay` (**36 tok**, 0 LLM calls) | **32–36 tok** | 0.58 s (warm) |
| **Tier-0 zero-browser read + TTL / `304`** | ArXiv `read` (**277 tok**, 646 ms) → TTL hit (**48 tok**, 367 ms) · SSR `__NEXT_DATA__` (**60 ms**) → `ETag 304` (**54 ms**, 0 body bytes) | **48 tok** (TTL) | 0.05–0.37 s |
| **TOON 25-card grid folding** | 25 product cards: `3,430` raw HTML chars (~858 tok) → `1,837` chars (~460 tok, **-46.4%**) with per-card price/rating/stock | **460 tok** | 0.35 s |

---

### 4-Tier Near-Zero-Token Architecture

1. **Built-In Zero-Browser Web & Platform Engine (`read` / `search`)** — Native stdlib readers & searchers for **GitHub**, **YouTube** (`--subtitles` transcript deduping), **Hacker News**, **Wikipedia**, **ArXiv**, **StackOverflow**, **V2EX**, **Reddit**, and the **general web** (clean HTML extractor + automatic **SSR hydration & JSON-LD** extraction for `__NEXT_DATA__` / `__NUXT__` / `__APOLLO_STATE__` + **`ETag` / `304 Not Modified`** caching + IDPI sanitization + Jina/Exa/DDG fallbacks), with `--grep` line filtering and zero browser RAM.
2. **Smart Tab-First Live Browser Bridge (`go`, `--attach`, `fetch`)** — Connects via the **SnapTab Bridge** MV3 extension (`ws://127.0.0.1:19226`, with `chrome.storage.session` tab persistence across MV3 sleeps) using native `chrome.tabs` + `chrome.scripting` (no CDP prompts, no automation banners). Includes **3-level progressive disclosure** (`--detail minimal|summary|full`), **open Shadow DOM / same-origin iframe piercing**, **RoadRunner-style TOON card folding**, **Quake-III 32-slot ring-buffer deltas (`--since <seq>`)**, **64-bit SimHash loop warnings**, **zero-vision Flutter Web accessibility activation**, and an opportunistic **W3C WebMCP (`navigator.modelContext`)** probe.
3. **Zero-Screenshot Windows Desktop & Installed App Control (`app`)** — Walks the **Windows UI Automation (UIA) Accessibility Tree** of any desktop window (File Explorer, Notepad, Office, VS Code, Slack, Spotify, native Save/Open dialogs) using the exact same `[ref]` + persisted `--diff` format, invokes controls directly via UIA `Invoke`/`Value`/`Toggle` patterns (no mouse movement needed), and discovers installed 0-token CLIs (`snaptab app installed`).
4. **Unified Cross-App Batching, Deterministic Assertions & Zero-Token Macros (`run` / `assert` / `macro`)** — Chain browser steps, `assert` post-conditions (`--url-contains`, `--text-contains`, `--exists`), and `app.*` desktop steps in a single command, or save parameterized `{{var}}` workflows for ~0-token replay.

---

## Architecture

```mermaid
flowchart LR
    A["AI Agent / Terminal"] -->|read / search| W["Built-In Web & Platform Engine (0 RAM)"]
    A -->|go / --attach / fetch| B["SnapTab Bridge (127.0.0.1:19225/19226)"]
    B <-->|Outbound WebSocket| C["SnapTab Bridge MV3 Extension"]
    C -->|chrome.tabs + chrome.scripting| D["Live Chrome / Edge / Brave Tabs"]
    A -->|app windows/snap/click/fill| U["Windows UIA Desktop Controller (127.0.0.1:19227)"]
    U -->|UI Automation Tree| N["Installed Windows Apps & Dialogs"]
    A -->|Standalone fallback| E["Persistent Playwright Daemon (127.0.0.1:19223)"]
```

---

## Quick Start

### Option 1: Let Your AI Agent Install It (1 Prompt)

Send this to your AI coding agent (Claude Code, Codex, Cursor, Antigravity, Gemini CLI):

```text
Install SnapTab following https://raw.githubusercontent.com/LinMhlaDoRh/snaptab/main/docs/install.md
```

### Option 2: Manual Install

```bash
uv tool install git+https://github.com/LinMhlaDoRh/snaptab.git
snaptab setup
```

Then complete the **one-time 10-second extension step** in Chrome, Edge, or Brave:

1. Open `chrome://extensions` (or `edge://extensions` / `brave://extensions`).
2. Turn ON **Developer mode** (top-right).
3. Click **Load unpacked**, paste the **exact full path** printed by `snaptab setup` (e.g. `C:\Users\<you>\.snaptab\extension` on Windows or `/Users/<you>/.snaptab/extension` on macOS) directly into the **Folder** box, and click **Select Folder**.
   - *(Tip: Select the `extension` subfolder containing `manifest.json`, not `.snaptab`. Or run `snaptab setup --open` to open it in Explorer/Finder.)*
4. Confirm the green **`ON`** badge appears on **SnapTab Bridge**.

*(Optional for Windows desktop control from sandboxed AI agents)*: Run `snaptab app daemon` once in your Windows terminal so sandboxed agents can reach your authorized desktop windows over `127.0.0.1:19227`.

---

## How to Activate in Your AI Agent

`snaptab setup` automatically installs SnapTab's global `SKILL.md` for **Claude Code, Codex, Cursor, Antigravity, Gemini CLI, GitHub Copilot**, and `~/.agents/skills/snaptab`.

To activate SnapTab in **any chat**, simply include the **`snaptab`** keyword in your prompt (for example, `"using snaptab, ..."`):

| What you want to do | Example prompt to your AI agent |
|---|---|
| **Continue in an open browser tab** | `"Using snaptab, check my open Chrome tab and fill out the form."` |
| **Target a specific browser** | `"Using snaptab on Edge, switch to my GitHub tab and read the latest PR comments."` |
| **Read any link with near-zero tokens** | `"Using snaptab, read https://github.com/LinMhlaDoRh/snaptab and explain how it works."` |
| **Search web / GitHub / HN / YouTube** | `"Using snaptab, search Hacker News for browser automation and summarize the top 3."` |
| **Control an installed Windows app** | `"Using snaptab, inspect my open Notepad window, add the summary, and press Ctrl+S."` |
| **Replay a saved 0-token workflow** | `"Using snaptab, run my site-search macro for 'playwright'."` |

> **Why mention `snaptab`?** Most AI agents default to built-in vision/screenshot browsers that burn 1,500–3,000+ tokens per step. Saying **"using snaptab"** tells your agent to use the `snaptab` skill & CLI instead — keeping your token usage near zero.

---

## Commands

### Built-In Zero-Browser Read & Search (0 Browser RAM)

```bash
snaptab read https://github.com/LinMhlaDoRh/snaptab
snaptab read https://www.youtube.com/watch?v=jNQXAC9IVRw --subtitles --grep "elephant"
snaptab read https://arxiv.org/abs/2303.08774 --max-chars 2000
snaptab search github "playwright" --limit 5
snaptab search hn "browser automation" --limit 5
snaptab search "latest python release" --limit 5
```

### Smart Tab-First & Live Open Tabs (`go` / `--attach` / `fetch`)

```bash
snaptab go github --snap                           # Reuse open GitHub tab (or open new tab) + snap
snaptab --attach tabs                              # List open tabs (compact URLs; --full for raw)
snaptab --attach --browser edge tabs               # Target Edge when multiple browsers are open
snaptab --attach fetch /api/me.json                # Authenticated in-tab fetch() reusing cookies
snaptab --attach snap --detail minimal             # Landmark-only summary (~300 chars)
snaptab --attach snap --viewport-only              # Active viewport controls + overflow counter
snaptab --attach snap --since 3                    # Lossless ring-buffer delta since snapshot #3
snaptab --attach snap --only inputs                # Only visible form inputs
snaptab --attach snap --match "save|submit"        # Filter interactive elements by regex/substring
snaptab --attach assert --url-contains /done --text-contains "Saved" --timeout-ms 5000
snaptab --attach grep "invoice|total" --context 1  # In-browser line grep
snaptab --attach forms                             # Structured form fields + select options
snaptab --attach tables --max-rows 20              # Compact pipe-delimited tables
snaptab --attach fill 1 "Deploy v2" --diff         # Fill + return only DOM diff
snaptab --attach click 4 --diff --cache-as checkout # Click + record durable selectors for 0-token replay
snaptab --attach replay checkout                   # 0-token warm replay (auto-heals if DOM selectors drift)
snaptab cache list                                 # List cached self-healing action intents
snaptab --attach upload ./chart.png                # CSP-safe file upload (no OS file picker needed)
```

### Zero-Screenshot Windows Desktop & Installed Apps (`app`)

```bash
snaptab app installed --match "code"               # Discover installed CLIs ([cli]) & desktop apps ([app])
snaptab app windows                                # List open Windows desktop windows
snaptab app snap Notepad                           # Compact UIA [ref] snapshot of Notepad (0 screenshots)
snaptab app fill 3 "Draft notes" --window Notepad  # Set text directly via UIA ValuePattern
snaptab app keys "Ctrl+S" --window Notepad         # Send keyboard shortcut
snaptab app click 4 --window Notepad --diff        # Invoke button via UIA InvokePattern + diff
snaptab app launch calc                            # Launch an installed app
snaptab app autostart                              # Auto-start desktop UIA daemon silently on Windows login
```

### Mixed Browser + Desktop Batching (`run`) & Zero-Token Macros (`macro`)

```bash
# Mix browser steps and `app.*` desktop steps in a single command
echo '[{"op":"go","target":"github"},{"op":"grep","pattern":"Release"},{"op":"app.focus","window":"Notepad"}]' | snaptab --attach run

# Save a parameterized macro once, replay anytime with ~0 tokens
echo '[{"op":"fill","target":"1","text":"{{query}}","submit":true},{"op":"wait","ms":800},{"op":"text","max_chars":2500}]' | snaptab macro save site-search --desc "Search current site"
snaptab --attach macro run site-search --var query="snaptab"
snaptab macro list
```

### Health Check

```bash
snaptab doctor
```

---

## Security & Privacy

- All local daemons (`19223`, `19225`, `19226`, `19227`) bind strictly to `127.0.0.1`, require a per-user `X-SnapTab-Token` (`~/.snaptab/auth.token`) + `Content-Type: application/json`, and reject cross-origin (`Origin`) HTTP and web-origin WebSocket requests.
- Password inputs (`type="password"`) are never read or printed by `snap` or `forms`.
- Indirect prompt-injection directives and zero-width spoofing characters are sanitized on extracted web/page text (optional `SNAPTAB_UNTRUSTED_FENCE=1` boundary wrapping).
- Anti-bot / human-verification gates (CAPTCHAs, Cloudflare Turnstile) are detected and halted cleanly — never bypassed.
- See [SECURITY.md](SECURITY.md) for full details.

## License

[MIT](LICENSE)
