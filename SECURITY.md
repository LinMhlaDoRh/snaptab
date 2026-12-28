# Security Policy

## Local-Only Architecture

SnapTab is designed to keep all browser and desktop control strictly on your local machine:

- **Loopback-only authenticated local servers**: The Extension Bridge (`127.0.0.1:19225` / `127.0.0.1:19226`), the optional Windows UIA Desktop Daemon (`127.0.0.1:19227`), and the standalone Playwright daemon (`127.0.0.1:19223`) bind exclusively to `127.0.0.1`. All local HTTP daemons require a per-user secret `X-SnapTab-Token` (`~/.snaptab/auth.token`) and `Content-Type: application/json`, and reject any cross-origin (`Origin`) HTTP requests. The WebSocket bridge enforces a strict extension-only `Origin` allowlist (`chrome-extension://`, `extension://`, `moz-extension://`), blocking `http://`, `https://`, `file://`, and `Origin: null` (sandboxed iframe CSWSH).
- **No external telemetry or credential collection**: SnapTab never sends cookies, passwords, session tokens, or authenticated `--attach` browsing data to any third-party service. *(Note: unauthenticated public `snaptab read` / `snaptab search` fallbacks may query public endpoints such as `r.jina.ai` or `mcp.exa.ai` only when direct HTTP extraction fails or for public web search.)*
- **Password inputs masked**: `snap` and `forms` intentionally omit `value` on `<input type="password">` fields so passwords are never echoed into an AI agent's context window.
- **Explicit user opt-in**:
  - Live browser tab control requires you to explicitly load the unpacked **SnapTab Bridge** extension in `chrome://extensions` (or `edge://extensions` / `brave://extensions`).
  - Sandboxed desktop UIA control requires you to explicitly start `snaptab app daemon` in your own user session (no admin/elevated privileges required).
- **No anti-bot or access-control bypasses**: SnapTab detects CAPTCHAs, Cloudflare Turnstile, and human-verification gates and halts cleanly so you can handle verification yourself.

## Reporting a Vulnerability

Please report security issues privately via [GitHub Security Advisories](https://github.com/LinMhlaDoRh/snaptab/security/advisories) or open an issue for non-sensitive bugs.
