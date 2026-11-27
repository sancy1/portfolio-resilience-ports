# Progress Log

## 2026-11-26 — Study + plan
- Read SPEC.md (21 sections) + all core C# sources (executor, 6 policy
  builders, pipeline, registry, classifier, emitter, sinks, contexts).
- Wrote FEATURES.md (F1–F21 isolated inventory) and PLAN.md (layout, language
  mapping, build order).
- Next: Phase A scaffold — copy SPEC.md, create language dirs, CI skeleton,
  conformance harness. Then Phase B engine per language.

## 2026-11-27 — Audit fixes + port parity
- Applied audit fixes F1–F15 across Java, Python, TypeScript ports.
- Python: 207/207 tests; TypeScript: 105/105; Java: 25 unit + 75 conformance.
- Added regression tests for F4/F6/F8/F10/F11/F12/F15 in all three ports.
- Java: added build.ps1/build.bat (javac-only, no Maven required) + README.

## 2026-11-27 (cont.) - F17-F20 parity
- Java: rated ~95% vs C# (all F1-F20 done; residue = DI/fluent-builder/LatencyTracker naming).
- F17 ResilientHttpClient added to Python (httpx extra) and TypeScript (fetch wrapper) + standard policy factories.
- Python F18: ResilienceAsgiMiddleware + ResilienceWsgiMiddleware (correlation header, structured log, re-raise).
- Python F19: config.py from_dict/from_json/from_env (snake_case, case-insensitive, __ nesting).
- Python F20: otel.py OtelLogSink/OtelMetricSink (opentelemetry._logs API, optional extra).
- Python: 225/225 tests pass. TypeScript still missing F18/F19/F20.

## 2026-11-27 (cont.) - Security audit fixes + CDCT
- Security audit F-01..F-07 fixed across all four ports: middleware log
  scrubbing (F-01), inbound correlation-id allowlist validation (F-02),
  TS CSPRNG id fallback (F-03), repo hygiene + READMEs (F-04), env-prefix
  boundary in from_env (F-05, all 4 languages), Java FileLogSink stderr
  (F-06), Go PAN scrubber regex parity (F-07).
- Regression tests added: Python +5, TypeScript +6, Go +5.
- Conformance vectors re-verified post-fix: Python 8/8, TS 49/49,
  Go all, Java 75/75 + TestRunner 36/36.
- CDCT harness added: `scripts/cdct.py` extracts fenced snippets from
  per-language READMEs and verifies them against actual code
  (Python exec, tsc --noEmit, go build/gofmt). All PASS.
- Doc accuracy pass: fixed python/README.md + typescript/README.md quick
  starts (wrong constructor/fallback signature), added missing
  `ResilienceEventEmitter` export to typescript/src/index.ts.
- Current totals: Python 230, TypeScript 125, Go all-pass, Java 36+75.
- TypeScript F18/F19/F20 are DONE (middleware.ts, config.ts, otel.ts) —
  the "still missing" note above is stale.

## 2026-11-27 (cont.) - CI, conformance docs, API docs, Pages
- `.github/workflows/ci.yml`: 5 jobs (python/ts/go/java/cdct).
- `conformance/README.md`: vector format + runner table.
- `.gitattributes`: linguist-generated/documentation rules so generated
  docs never skew the GitHub language bar.
- Auto-generated API docs for all 4 languages under `docs/api/`:
  pdoc (Python), typedoc (TS, added as devDependency), javadoc (Java),
  `scripts/gendocs_go.py` Markdown from `go doc` (Go).
- `docs/index.md` + `_config.yml`: GitHub Pages landing (cayman theme)
  linking per-language guides + API references.
- Root `README.md`: badges, capability table, 4 quick starts, links.
- CDCT extended: root README snippets now checked too; Java checker
  implemented (javac against main sources); TS checker emits one module
  per snippet to avoid declaration collisions. All PASS.

## 2026-11-27 (cont.) - Go module published
- Module path corrected to `github.com/sancy1/portfolio-resilience-ports/go`
  (the bare `/portfolio-resilience` path is owned by the C# repo).
- Subdirectory module ⇒ tag convention `go/v0.1.0` (not `v0.1.0`).
- Verified: `go get github.com/sancy1/portfolio-resilience-ports/go@v0.1.0`
  resolves from a clean consumer module; `go list -m` shows v0.1.0.
- pkg.go.dev indexing pending (automatic, may take hours).
- Fixed CI flake: `concurrent map writes` in Go payment-safe-order
  conformance test (mutex-guarded `seen` map; hedge/timeout goroutines).
- Root README rewritten to mirror the C# NuGet page depth (why-it-exists,
  Polly comparison, features-in-depth, roadmap); CDCT stubs added for
  composition snippets. All 4 CDCT PASS.
