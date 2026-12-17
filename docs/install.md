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

`snaptab setup` unpacks the bundled Manifest V3 **SnapTab Bridge** extension to `~/.snaptab/extension`, installs `SKILL.md` for detected AI coding agents, and starts the local WebSocket bridge (`ws://127.0.0.1:19226`).

## 2. One-Time Extension Load (For Live Browser Tabs)

Ask the user to complete this 10-second step in Chrome, Edge, or Brave:

1. Open `chrome://extensions` (or `edge://extensions` / `brave://extensions`).
2. Turn ON **Developer mode** (top-right).
3. Click **Load unpacked** and select `~/.snaptab/extension` (exact path is printed by `snaptab setup`).
4. Confirm the green **`ON`** badge appears on **SnapTab Bridge**.

## 3. Verify

```bash
snaptab --version
snaptab doctor
snaptab --attach tabs
```

## Optional: Enable 14-Platform Read/Search (Agent Reach)

If the user also wants structured reading & search for GitHub, YouTube, Reddit, X, Bilibili, V2EX, and more, install [Agent Reach](https://github.com/Panniantong/Agent-Reach). SnapTab detects `agent-reach` automatically when present on `PATH`.

See [troubleshooting.md](troubleshooting.md) for common issues.
