# Security Policy

## Local-Only Architecture

SnapTab is designed to keep all browser control strictly on your local machine:

- **Loopback-only servers**: Both the Extension Bridge (`127.0.0.1:19225` / `127.0.0.1:19226`) and the standalone Playwright daemon (`127.0.0.1:19223`) bind exclusively to `127.0.0.1`. They are not reachable from other devices on your network.
- **No external telemetry or credential collection**: SnapTab never sends cookies, passwords, or browsing history to any third-party service.
- **Password inputs masked**: `snap` and `forms` intentionally omit `value` on `<input type="password">` fields so passwords are never echoed into an AI agent's context window.
- **No silent browser hijacking**: Controlling your live browser requires explicitly loading the unpacked **SnapTab Bridge** extension yourself in `chrome://extensions` (or `edge://extensions` / `brave://extensions`).

## Reporting a Vulnerability

Please report security issues privately via [GitHub Security Advisories](https://github.com/LinMhlaDoRh/snaptab/security/advisories) or open an issue for non-sensitive bugs.
