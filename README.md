<h1 align="center">⚡ SnapTab</h1>

<p align="center">
  <strong>Near-zero-token unified browser, web/platform, and Windows desktop control for AI agents.</strong><br/>
  Control your open Chrome/Edge/Brave tabs, read & search sites without a browser, and operate installed Windows apps — zero screenshots, zero CDP prompts, zero automation banners.
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=for-the-badge" alt="MIT License"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.10+-green.svg?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.10+"></a>
  <a href="https://github.com/LinMhlaDoRh/snaptab/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/LinMhlaDoRh/snaptab/ci.yml?style=for-the-badge&label=CI" alt="CI Status"></a>
</p>

<p align="center">
  <a href="#quick-start">Quick Start</a> ·
  <a href="docs/install.md">AI Agent Install Guide</a> ·
  <a href="#commands">Commands</a> ·
  <a href="docs/troubleshooting.md">Troubleshooting</a>
</p>

---

## Why SnapTab?

Most browser MCP servers and computer-use vision agents burn thousands of tokens on every step:

| Approach | Typical Cost (10-Step Task) | Live Logged-In Tabs | Native Desktop Apps | Prompts / Banners |
|---|---|---|---|---|
| Vision / Computer-Use Screenshot Loops | ~18,000–32,000 tokens | Rarely | Yes (fragile pixels) | Automation bar |
| Raw HTML / MCP Server (35+ Tool Schemas) | ~5,000–12,000 tokens | Rarely | Separate MCP server | CDP prompt / bar |
| Raw CDP (`chrome://inspect`) | ~3,000–8,000 tokens | Yes | No | Re-prompts `"Allow remote debugging?"` |
| **SnapTab v0.3** | **~120–450 tokens** *(~5–10 tokens via `macro`)* | **Yes (Chrome, Edge, Brave)** | **Yes (Windows UIA tree)** | **None (MV3 extension bridge)** |

### 4-Tier Zero-Token Architecture

1. **Built-In Zero-Browser Web & Platform Engine (`read` / `search`)**: Native stdlib readers & searchers for **GitHub**, **YouTube** (`--subtitles` transcript deduping), **Hacker News**, **Wikipedia**, **ArXiv**, **StackOverflow**, **V2EX**, **Reddit**, and the **general web** (clean HTML extractor + Jina Reader + Exa free search + DuckDuckGo fallback), with `--grep` line filtering — zero browser RAM, no external `agent-reach` required.
2. **Smart Tab-First Live Browser Bridge (`go`, `--attach`, `fetch`)**: Connects via the **SnapTab Bridge** MV3 extension (`ws://127.0.0.1:19226`) using native `chrome.tabs` + `chrome.scripting` (zero CDP prompts, zero automation banners). `snaptab go <url|keyword> --snap` reuses an already-open tab in-place or opens a new tab; `snaptab --attach fetch <path>` executes authenticated in-tab `fetch()` calls reusing your real session cookies.
3. **Zero-Screenshot Windows Desktop & Installed App Control (`app`)**: Walks the **Windows UI Automation (UIA) Accessibility Tree** of any desktop window (File Explorer, Notepad, Office, VS Code, Slack, Spotify, native Save/Open dialogs) using the exact same `[ref]` + `--diff` format as browser `snap`, invokes controls directly via UIA `Invoke`/`Value`/`Toggle` patterns (no mouse needed), and discovers installed direct 0-token CLIs (`snaptab app installed`).
4. **Unified Cross-App Batching & Zero-Token Macros (`run` / `macro`)**: Chain browser steps and `app.*` desktop steps in a single command, or save parameterized `{{var}}` workflows for ~0-token replay.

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
3. Click **Load unpacked** and select `~/.snaptab/extension` (printed by `snaptab setup`).
4. A green **`ON`** badge appears on **SnapTab Bridge** when connected.

*(Optional for Windows desktop control from sandboxed AI agents)*: Run `snaptab app daemon` once in your Windows terminal so sandboxed agents can reach your authorized desktop windows over `127.0.0.1:19227`.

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
snaptab --attach snap --only inputs                # Only visible form inputs
snaptab --attach snap --match "save|submit"        # Filter interactive elements by regex/substring
snaptab --attach grep "invoice|total" --context 1  # In-browser line grep
snaptab --attach forms                             # Structured form fields + select options
snaptab --attach tables --max-rows 20              # Compact pipe-delimited tables
snaptab --attach fill 1 "Deploy v2" --diff         # Fill + return only DOM diff
snaptab --attach click 4 --diff                    # Click + return only DOM diff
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

- All local daemons bind strictly to `127.0.0.1` — never exposed to your LAN or internet.
- Password inputs (`type="password"`) are never read or printed by `snap` or `forms`.
- Anti-bot / human-verification gates (CAPTCHAs, Cloudflare Turnstile) are detected and halted cleanly — never bypassed.
- See [SECURITY.md](SECURITY.md) for details.

## License

[MIT](LICENSE)
