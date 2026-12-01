## Summary

<!-- Briefly describe what this PR changes and why. -->

## Architectural & Quality Checklist

- [ ] `core/` remains pure sync sans-I/O (zero `httpx` or driver imports)
- [ ] All new/updated models use frozen Pydantic v2 and round-trip through JSON
- [ ] Unrecognized webhook shapes emit `UnknownEvent` instead of raising `ValidationError`
- [ ] No live network calls in tests (`httpx.MockTransport` or `FakeMetaTransport` only)
- [ ] Any new webhook fixtures in `tests/fixtures/` are fully sanitized (no tokens, phone numbers, or PII)
- [ ] `uv run ruff check .` passes
- [ ] `uv run mypy src tests` passes (`strict = true`)
- [ ] `uv run pytest -v` passes
