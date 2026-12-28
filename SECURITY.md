# Security Policy

## Local-Only Architecture

SnapTab is designed to keep all browser and desktop control strictly on your local machine:

- **Loopback-only authenticated local servers**: The Extension Bridge (`127.0.0.1:19225` / `127.0.0.1:19226`), the optional Windows UIA Desktop Daemon (`127.0.0.1:19227`), and the standalone Playwright daemon (`127.0.0.1:19223`) bind exclusively to `127.0.0.1`. All local HTTP daemons require a per-user secret `X-SnapTab-Token` (`~/.snaptab/auth.token`, protected on Windows with a Win32 `SE_DACL_PROTECTED` ACL granting Full Access only to the current user SID and `SYSTEM`) and `Content-Type: application/json`, and reject any cross-origin (`Origin`) HTTP requests.
- **Pinned Extension & Native Messaging**: The bundled MV3 extension embeds a deterministic 2048-bit RSA public key (`hoahpellelagommhpigdiijbhmekbiod`) and bootstraps via Chrome Native Messaging (`com.snaptab.bridge`). The WebSocket bridge rejects unpinned `chrome-extension://` origins, blocks `http://`, `https://`, `file://`, and `Origin: null` (CSWSH), and requires a valid `auth.token` from any client omitting `Origin`.
- **Declarative Policy & 4-Layer IDPI**: Supports optional `~/.snaptab/policy.json` (`forbid > approve > permit`, fail-closed on malformed JSON), dispatch-time `{{secret:NAME}}` substitution, observation-bound `@<snap_id>:<ref>` checks (`STALE_REF`), single-use `SNAPTAB_APPROVAL_TOKEN` verification, default-ON Spotlighting (`SNAPTAB_UNTRUSTED_FENCE=0` to opt out), Unicode/BiDi/Tag/PUA stripping, and CaMeL `block_tainted_sinks`.
- **No external telemetry or credential collection**: SnapTab never sends cookies, passwords, session tokens, or authenticated `--attach` browsing data to any third-party service. *(Note: unauthenticated public `snaptab read` / `snaptab search` fallbacks may query public endpoints such as `r.jina.ai` or `mcp.exa.ai` only when direct HTTP extraction fails or for public web search.)*
- **Password & Clipboard Privacy**: `snap` and `forms` omit `value` on `<input type="password">` fields, the `.NET 10` UIA worker redacts `UIA_IsPasswordPropertyId` values, and `snaptab app clipboard-secret` sets Windows `ExcludeClipboardContentFromMonitorProcessing` / `CanIncludeInClipboardHistory` privacy flags.
- **Explicit user opt-in**:
  - Live browser tab control requires you to explicitly load the unpacked **SnapTab Bridge** extension in `chrome://extensions` (or `edge://extensions` / `brave://extensions`).
  - Sandboxed desktop UIA control requires you to explicitly start `snaptab app daemon` in your own user session (no admin/elevated privileges required).
- **No anti-bot or access-control bypasses**: SnapTab detects CAPTCHAs, Cloudflare Turnstile, and human-verification gates and halts cleanly so you can handle verification yourself.

## Reporting a Vulnerability

Please report security issues privately via [GitHub Security Advisories](https://github.com/LinMhlaDoRh/snaptab/security/advisories) or open an issue for non-sensitive bugs.
