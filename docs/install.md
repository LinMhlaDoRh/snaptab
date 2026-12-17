# Install or Update SnapTab

For the AI agent or developer installing SnapTab.

## 0. Prerequisites

- Python 3.10+ and `uv` (`uv --version`).
  - If `uv` is missing:
    - macOS / Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
    - Windows: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`

## 1. Install or Upgrade

```bash
uv tool install --force git+https://github.com/LinMhlaDoRh/snaptab.git
snaptab setup
```

`snaptab setup` unpacks the bundled Manifest V3 **SnapTab Bridge** extension to `~/.snaptab/extension`, validates `manifest.json` + `background.js`, installs `SKILL.md` for detected AI coding agents (Claude Code, Codex, Cursor, Antigravity, Gemini CLI, Copilot, and `~/.agents/skills/snaptab`), and starts the local WebSocket bridge (`ws://127.0.0.1:19226`).

## 2. One-Time Extension Load (For Live Browser Tabs)

Ask the user to complete this 10-second step in Chrome, Edge, or Brave:

1. Open `chrome://extensions` (or `edge://extensions` / `brave://extensions`).
2. Turn ON **Developer mode** (top-right).
3. Click **Load unpacked**.
4. **Paste the exact path** printed by `snaptab setup` (for example `C:\Users\<you>\.snaptab\extension` on Windows or `/Users/<you>/.snaptab/extension` on macOS) directly into the **Folder** input box and click **Select Folder**.
   - Tip: You must select the `extension` subfolder (the one containing `manifest.json`), **not** `.snaptab` itself.
   - Tip: If you previously installed an older bridge extension using port `19226`, click **Remove** on the old extension first so there is no conflict.
5. Confirm the green **`ON`** badge appears on **SnapTab Bridge**.

## 3. Optional: Enable Windows Desktop App Control for Sandboxed Agents

On Windows, `snaptab app ...` works directly in any normal terminal. If you run AI agents inside a sandboxed shell (such as Antigravity or containerized runners), start the user-session Windows UIA daemon once in a regular Windows terminal:

```powershell
snaptab app daemon
```

This binds strictly to `127.0.0.1:19227` so your AI agents can inspect and interact with authorized Windows desktop apps without screenshots.

## 4. Verify

```bash
snaptab --version
snaptab doctor
snaptab read https://github.com/LinMhlaDoRh/snaptab --grep "SnapTab"
snaptab --attach tabs
```

## 5. How to Activate SnapTab in Any AI Chat

Once `snaptab setup` has installed `SKILL.md`, simply include the **`snaptab`** keyword in your prompt:

- *"Using snaptab, check my open Chrome tab and fill out the form."*
- *"Using snaptab, read `https://github.com/owner/repo` and summarize the setup."*
- *"Using snaptab, search Hacker News for browser automation."*
- *"Using snaptab, inspect my open Notepad window and save it."*

See [troubleshooting.md](troubleshooting.md) for common issues.
