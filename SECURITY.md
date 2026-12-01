# Security Policy

## Supported Versions

| Version | Supported |
| :--- | :--- |
| `0.1.x` | ✅ Yes |
| `0.2.x` | 🚧 In development |

---

## Reporting a Vulnerability

**Please do not report security vulnerabilities through public GitHub issues.**

If you discover a security issue (such as an SSRF bypass, webhook signature validation flaw, secret/token leak in logs/repr/exceptions, or unsafe redirect handling):

1. Report it privately via **GitHub Security Advisories** ("Report a vulnerability" under the repository's **Security** tab) or contact the repository maintainers directly.
2. Include:
   - Affected module(s) and version
   - Minimal reproduction steps or proof-of-concept using **sanitized dummy data**
   - Impact assessment and suggested remediation (if known)
3. **Never** attach live Meta access tokens, App Secrets, or real customer PII/phone numbers to a report.

We aim to acknowledge reports within **48 hours** and coordinate a fix and disclosure timeline promptly.

---

## Security Architecture & Guarantees

`meta-agent-bridge` enforces defense-in-depth defaults for multi-tenant AI agents:

### 1. Webhook Authenticity (`src/meta_agent_bridge/core/crypto.py`)
- `SocialBridge.parse_webhook()` enforces `X-Hub-Signature-256` HMAC-SHA256 verification **by default** (`verify_signature=True`) using constant-time `hmac.compare_digest`.
- Supports a `Sequence[str]` of candidate secrets (required for Instagram Login apps that use both a Meta App Secret and an Instagram App Secret) without early-return timing leaks.
- `verify_hub_challenge()` validates `hub.mode == "subscribe"` and compares `hub.verify_token` in constant time.
- **Deployment rule:** Keep `verify_signature=True` in production unless signature verification is already strictly enforced by a trusted upstream edge proxy.

### 2. Credential Isolation & Secret Redaction (`core/credentials.py`, `transport/http.py`)
- All Bearer tokens are stored in `pydantic.SecretStr` so secrets never appear in `repr()`, `str()`, or `MetaError` tracebacks.
- `GraphTransport` **never** binds `Authorization` headers to a shared `httpx.AsyncClient`; tokens are sent strictly per request so one connection pool can safely serve multiple tenants.

### 3. SSRF-Safe Media Fetching (`src/meta_agent_bridge/transport/media.py`)
- `MediaDownloader` validates all inbound media URLs before issuing any request:
  - Requires `https://` scheme and rejects embedded URL credentials (`user:pass@host`).
  - Rejects all raw IPv4/IPv6 literals (blocking loopback, RFC 1918 private networks, link-local `169.254.169.254` cloud metadata endpoints, and IPv6 ULA/loopback) as well as `localhost`, `.local`, and `.internal`.
  - Enforces an explicit Meta CDN host suffix allowlist (`.fbcdn.net`, `.cdninstagram.com`, `.fbsbx.com`, `.whatsapp.net`, `.facebook.com`, `.instagram.com`).
  - Disables automatic redirects (`follow_redirects=False`), manually re-validating every `Location` target against the allowlist (up to `max_redirects=3`) and stripping `Authorization` headers if the host changes.
  - Enforces a `max_bytes` payload cap (default 25 MiB).

### 4. No PII in Library Logs
- Library loggers (`meta_agent_bridge.*`) never log message contents, phone numbers, BSUIDs, user names, or tokens at `INFO` or `WARNING` — only HTTP method, path, status code, error category, and `fbtrace_id`.
- Downstream applications remain responsible for scrubbing PII in their own agent/framework telemetry and honoring Meta's ephemeral media restrictions (e.g., never caching Instagram `story_mention` media).
