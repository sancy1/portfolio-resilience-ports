# Implementation Plan — portfolio-resilience-ports

Ports of `Portfolio.Resilience` (C#, NuGet) to **Python, TypeScript, Go, Java**.
C# repo (`portfolio-resilience`) is READ-ONLY reference — never commit/push there.
This repo is the only thing pushed to GitHub: `sancy1/portfolio-resilience-ports`.

## Repo layout (mirrors ApiPilot-Ports / FlowSemantics)

```
portfolio-resilience-ports/
  SPEC.md                  # copy of C# SPEC.md (contract, spec wins)
  FEATURES.md              # isolated feature inventory (F1..F21)
  conformance/
    vectors/*.json         # shared deterministic vectors
    README.md
  python/                  # portfolio-resilience on PyPI
    src/portfolio_resilience/
    tests/  (unit + integration + conformance runner)
    pyproject.toml
  typescript/              # @portfolio-resilience/* on npm
    src/  tests/  package.json  tsconfig.json
  go/                      # github.com/sancy1/portfolio-resilience-ports/go
    *.go  go.mod  cmd/conformance/
  java/                    # io.github.sancy1:portfolio-resilience on Maven Central
    src/main/java/...  src/test/java/...  pom.xml
  docs/                    # per-language guides + shared docs
  scripts/                 # smoke tests, docs-snippets CDCT
  .github/workflows/       # ci.yml, publish-{python,typescript,go,java}.yml, docs.yml
```

## Language mapping decisions

| Concern | Python | TypeScript | Go | Java |
|---|---|---|---|---|
| Async model | asyncio (+ sync facade via asyncio.run) | Promise/async-await | goroutines + context.Context | CompletableFuture (Java 21 ScopedValue for ambient; fallback explicit Context) |
| Ambient storage | contextvars.ContextVar | AsyncLocalStorage | context.Context value | ScopedValue (JDK21) |
| Cancellation | asyncio.CancelledError / token param | AbortSignal | context.Context | CancellationToken custom / CompletableFuture.cancel |
| Clock/RNG/delay injection | params | params | params | params |
| HTTP layer | httpx wrapper (optional extra) + ASGI/WSGI mw | fetch wrapper + express/fastify/hono mw | http.RoundTripper + net/http mw | java.net.http decorator + servlet filter (optional) |
| Package name | `portfolio-resilience` (PyPI) | `@portfolio-resilience/core` (npm) | `.../go` module | `io.github.sancy1:portfolio-resilience` (Maven) |

Zero third-party runtime deps in core for all four (stdlib only).
Optional extras: Python `[http]`, TS adapters, Go otel (phase 2), Java servlet.

## Build order (feature isolation → language verticals)

Phase A — contract skeleton (all languages):
1. Copy SPEC.md; scaffold dirs, CI matrix, conformance runner harness.
2. Core types per language: options/PolicyDefinition, ResilienceException,
   category enum, event type enum, ResilienceEvent.

Phase B — engine per language (same order every time):
3. F5/F6/F7 ambient contexts (correlation, idempotency, time budget)
4. F2 ErrorClassifier
5. F8 Retry → F10 Timeout → F9 Circuit (injectable clock)
6. F11 RateLimiter → F12 Bulkhead → F13 Hedging (injectable delay)
7. F14 Pipeline/Wrap/PaymentSafe/Composite/Builder
8. F15 Executor + F3 emitter + F4 metrics + F16 sinks/scrubber
9. F17 HTTP + F18 middleware + F19 config binding

Phase C — conformance vectors authored against C# behavior, all runners green.

Phase D — tests: unit + integration per language; CDCT doc-snippet checks.

Phase E — publish: PyPI (OIDC), npm, Go (auto-index), Maven Central (GPG).
Smoke test every artifact from registry. Docs site per language.

## Tracking
- Progress log: `PROGRESS.md` (updated each session).
- Per-language status table below.

## Status

| Language | Scaffold | Core engine | Conformance | Tests | Published |
|---|---|---|---|---|---|
| Python | ✅ | ✅ F1–F20 | ✅ vectors | ✅ 230 | ⬜ |
| TypeScript | ✅ | ✅ F1–F20 | ✅ vectors | ✅ 125 | ⬜ |
| Go | ✅ | ✅ F1–F20 | ✅ vectors | ✅ all pass | ⬜ |
| Java | ✅ | ✅ F1–F20 | ✅ 75 vectors | ✅ 36+75 | ⬜ |

CDCT doc-snippet checks: `scripts/cdct.py` (Phase D) — all PASS.

Docs site: `docs/` (GitHub Pages, cayman theme) + auto-generated API
references for all 4 languages under `docs/api/` (pdoc / typedoc /
javadoc / `scripts/gendocs_go.py`). Marked `linguist-generated` in
`.gitattributes` — excluded from the language bar.
