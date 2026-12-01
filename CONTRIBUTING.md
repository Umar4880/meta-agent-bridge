# Contributing to `meta-agent-bridge`

Thank you for contributing to `meta-agent-bridge`! This project is built around strict architectural boundaries, verified Meta Graph API constraints, and high-signal test coverage.

---

## 1. Local Development Setup

Requires **Python 3.12+** and [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync
```

Run the full verification suite before and after your changes:

```bash
uv run ruff check .
uv run mypy src tests
uv run pytest -v
```

All three checks (`ruff`, `mypy --strict`, and `pytest`) must pass with zero warnings or errors before opening a PR.

---

## 2. Architectural Invariants (Non-Negotiable)

All contributions must preserve these core design invariants:

1. **Strict Dependency Direction:**
   ```text
   bridge.py ──▶ drivers/ & transport/ ──▶ core/
   ```
   - `core/` is **100% pure sync sans-I/O**: it must never import `httpx`, `drivers/`, or `transport/`.
   - `drivers/` may depend only on `core/`.
   - Keep `SocialBridge` lazily exported in `src/meta_agent_bridge/__init__.py` so importing `meta_agent_bridge.core` never triggers `httpx` imports.

2. **Immutable, Pure-Data Models:**
   - All models use Pydantic v2 with `ConfigDict(frozen=True, extra="ignore")` (or `"forbid"` on credentials).
   - Never attach bound HTTP clients or `.reply()` methods to `AgentEvent` or `CompiledPlan`; every event and plan must round-trip cleanly through JSON.

3. **Never Crash on Unknown Webhooks:**
   - Unrecognized Meta webhook fields, new attachment types, or malformed items must return `UnknownEvent` rather than raising `ValidationError`.

4. **Flat Error Taxonomy:**
   - Do **not** add per-error-code exception subclasses. Map `(surface, code, subcode)` declaratively in `ERROR_MAP` inside `src/meta_agent_bridge/core/errors.py`.

5. **Verified Meta Platform Constraints:**
   - Update `CapabilityProfile` (`verified_on: date`) when adding or changing platform limits.
   - Respect WhatsApp BSUID (`recipient` vs. `to`) and coupled `typing` + `mark_read` rules.
   - Never emit deprecated Messenger tags (`CONFIRMED_EVENT_UPDATE`, `POST_PURCHASE_UPDATE`, `ACCOUNT_UPDATE`) or automatic `HUMAN_AGENT` tags.
   - Honor Instagram's `(media + quick_replies)` separation in `core/compiler.py`.

---

## 3. Coding Standards

- **Python 3.12+ syntax:** Use `from __future__ import annotations`, `X | Y` unions, `type` aliases, and `StrEnum`.
- **Strict typing:** Complete type annotations on all public functions, methods, and tests; zero `Any` leaks in public APIs (except `raw: dict[str, Any]` and JSON body payloads).
- **Formatting & Linting:** `ruff` with `line-length = 100` and rules `E, F, I, UP, B, SIM, ASYNC, RUF`.
- **Docstrings:** Concise Google-style docstrings on all public classes, functions, methods, and protocols.
- **No PII Logging:** Library loggers (`meta_agent_bridge.*`) must never log message text, phone numbers, BSUIDs, tokens, or user names at `INFO` or `WARNING`.

---

## 4. Testing Requirements

- **Zero live network calls:** Use `httpx.MockTransport` for HTTP/transport tests and `FakeMetaTransport` from `meta_agent_bridge.testing` for integration tests.
- **Sanitized fixtures:** Store webhook parser test payloads under `tests/fixtures/{whatsapp,messenger,instagram}/`. Always scrub real phone numbers, access tokens, app secrets, and personal user names/IDs before committing fixtures.
- **Boundary & round-trip tests:** New event types, steps, or error categories must include JSON round-trip serialization tests in `tests/core/`.

---

## 5. Pull Request Checklist

1. Follow the phased build order when implementing multi-layer features (`core/` → `transport/` → `drivers/` → `bridge.py` & `testing/`).
2. Keep changes focused and update `README.md` if public APIs or capability matrices change.
3. Confirm `uv run ruff check .`, `uv run mypy src tests`, and `uv run pytest -v` all pass.
