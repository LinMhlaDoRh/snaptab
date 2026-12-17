<h1 align="center">⚡ SnapTab</h1>

<p align="center">
  <strong>Near-zero-token live & headless browser control for AI agents.</strong><br/>
  Control your already-open Chrome, Edge, or Brave tabs — no screenshots, no CDP prompts, no automation banners.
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

Most browser MCP servers and vision agents burn through your context window on every click:

| Approach | Typical Cost per Step | Live Logged-In Tabs | Chrome Prompts / Banners |
|---|---|---|---|
| Raw HTML / DOM dump | ~15,000+ tokens | No (fresh browser) | Automation bar |
| Vision / Screenshot loops | ~1,500–2,000 tokens | Rarely | Automation bar |
| Raw CDP (`chrome://inspect`) | ~300–800 tokens | Yes | Re-prompts `"Allow remote debugging?"` |
| **SnapTab (`--attach`)** | **~15–150 tokens** (`snap --diff`, `grep`, `forms`) | **Yes (Chrome, Edge, Brave)** | **None (MV3 extension bridge)** |

### Key Capabilities

- **Zero-prompt live tab control (`--attach`)**: Uses a local Manifest V3 extension (**SnapTab Bridge**) over `ws://127.0.0.1:19226` with native `chrome.tabs` and `chrome.scripting` APIs. Continues right where you left off in your logged-in tabs with zero CDP dialogs and zero *"controlled by automated test software"* banners.
- **Compact `[ref]` snapshots + DOM diffing (`--diff`)**: Maps visible interactive elements to short handles (`[1] btn "Save"`) and supports `--diff` directly on `snap`, `click`, `fill`, `type`, `select`, `press`, and `tab` so follow-up steps send *only* what changed.
- **In-browser filtering before tokens hit your LLM**:
  - `grep "<pattern>"` — returns only matching line numbers & lines.
  - `snap --only inputs|buttons|links` and `snap --match "<regex>"` — filters elements inside the page.
  - `forms` & `tables` — extracts form fields (with `@ref`s and `<select>` options) or compact pipe-delimited tables without page prose.
- **Single-call batching (`run`) & zero-token `macro`s**: Save repeatable workflows with `{{var}}` placeholders and replay them in one command with zero intermediate LLM turns.
- **Fast stdlib-only CLI**: Zero heavy top-level imports in `cli.py` (~500 ms startup).
- **Optional [Agent Reach](https://github.com/Panniantong/agent-reach) integration**: Unified `read`, `search`, `reach`, and `doctor` across 14 platforms (GitHub, YouTube, Reddit, X/Twitter, Bilibili, V2EX, Xiaohongshu, LinkedIn, BOSS Zhipin, Xueqiu, Facebook, Instagram, Xiaoyuzhou, Web).

---

## Architecture

```mermaid
flowchart LR
    A["AI Agent / Terminal"] -->|snaptab CLI| B["Local Bridge (127.0.0.1:19225/19226)"]
    B <-->|Outbound WebSocket| C["SnapTab Bridge MV3 Extension"]
    C -->|chrome.tabs + chrome.scripting| D["Your Live Chrome / Edge / Brave Tabs"]
    A -->|Standalone mode| E["Persistent Playwright Daemon (127.0.0.1:19223)"]
    A -->|read / search / reach| F["Agent Reach (optional, 14 platforms)"]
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

---

## Commands

### Live Open Tabs (`--attach`)

```bash
snaptab --attach tabs                              # List open tabs (compact URLs; --full for raw)
snaptab --attach --browser edge tabs               # Target Edge when multiple browsers are open
snaptab --attach tab github --snap                 # Switch tab by keyword + snap in 1 call
snaptab --attach snap --only inputs                # Only visible form inputs
snaptab --attach snap --match "save|submit"        # Filter interactive elements by regex/substring
snaptab --attach grep "invoice|total" --context 1  # In-browser line grep
snaptab --attach forms                             # Structured form fields + select options
snaptab --attach tables --max-rows 20              # Compact pipe-delimited tables
snaptab --attach fill 1 "Deploy v2" --diff         # Fill + return only DOM diff
snaptab --attach click 4 --diff                    # Click + return only DOM diff
snaptab --attach type 2 "Hello" --clear --submit   # Keystroke typing (works on contenteditable)
snaptab --attach screenshot ./page.png             # Save screenshot to disk (never dumped inline)
```

### Batching (`run`) & Zero-Token Macros (`macro`)

```bash
# Run multiple steps in one command (pipe via stdin on PowerShell or bash)
echo '[{"op":"fill","target":"1","text":"hello"},{"op":"click","target":"2"},{"op":"grep","pattern":"Saved"}]' | snaptab --attach run

# Save a parameterized macro once, replay anytime with zero intermediate LLM turns
echo '[{"op":"fill","target":"1","text":"{{query}}","submit":true},{"op":"wait","ms":800},{"op":"text","max_chars":2500}]' | snaptab macro save site-search --desc "Search current site"
snaptab --attach macro run site-search --var query="playwright"
snaptab macro list
```

### Standalone Persistent Browser

```bash
snaptab open https://example.com --snap
snaptab text --max-chars 3500
snaptab stop
```

### Unified Platform Read & Search (Optional Agent Reach)

```bash
snaptab read https://github.com/LinMhlaDoRh/snaptab
snaptab search github "playwright" --limit 5
snaptab doctor
```

---

## Security & Privacy

- All local daemons bind strictly to `127.0.0.1` — never exposed to your LAN or internet.
- Password inputs (`type="password"`) are never read or printed by `snap` or `forms`.
- No cookies, tokens, or page contents are ever sent to external servers by SnapTab.
- See [SECURITY.md](SECURITY.md) for details.

## License

[MIT](LICENSE)
