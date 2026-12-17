# Changelog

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
