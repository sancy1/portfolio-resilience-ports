# Portfolio.Resilience

Resilience pipeline ports for **Python, TypeScript, Go, and Java** — a faithful
multi-language port of the C# `Portfolio.Resilience` library.

Retry · Circuit breaker · Timeout · Rate limiter · Bulkhead · Hedging ·
Idempotency · Correlation · Time budgets · PCI-safe event scrubbing

➡️ **[Full "what ships in the box" inventory (22 concerns)](https://github.com/sancy1/portfolio-resilience-ports#what-ships-in-the-box)**

---

## Ports

| Language | Package | Guide | API Reference |
|----------|---------|-------|---------------|
| 🐍 Python | `portfolio-resilience` (PyPI) | [README](https://github.com/sancy1/portfolio-resilience-ports/blob/main/python/README.md) | [PyPI](https://pypi.org/project/portfolio-resilience/) · [API docs](api/python/index.html) |
| 📘 TypeScript | `@portfolio-resilience/core` (npm) | [README](https://github.com/sancy1/portfolio-resilience-ports/blob/main/typescript/README.md) | [npm](https://www.npmjs.com/package/@portfolio-resilience/core) · [API docs](api/typescript/index.html) |
| 🐹 Go | `github.com/sancy1/portfolio-resilience-ports/go` | [README](https://github.com/sancy1/portfolio-resilience-ports/blob/main/go/README.md) | [API docs (pkg.go.dev)](https://pkg.go.dev/github.com/sancy1/portfolio-resilience-ports/go) · [Pages](api/go/index.html) |
| ☕ Java | `io.github.sancy1:portfolio-resilience` (Maven) | [README](https://github.com/sancy1/portfolio-resilience-ports/blob/main/java/README.md) | [API docs](api/java/index.html) |

## Contract & conformance

All four ports implement the same contract defined in
[SPEC.md](https://github.com/sancy1/portfolio-resilience-ports/blob/main/SPEC.md)
and are verified against shared deterministic vectors in
[`conformance/vectors/`](https://github.com/sancy1/portfolio-resilience-ports/tree/main/conformance/vectors)
(see [conformance/README.md](https://github.com/sancy1/portfolio-resilience-ports/blob/main/conformance/README.md)).

Feature inventory: [FEATURES.md](https://github.com/sancy1/portfolio-resilience-ports/blob/main/FEATURES.md) ·
Implementation plan: [PLAN.md](https://github.com/sancy1/portfolio-resilience-ports/blob/main/PLAN.md)

## Documentation

- **API references** (auto-generated): linked per language in the table above.
- **User guides**: each language directory has a `README.md` with install,
  quick start, and feature mapping.
- **Specification**: `SPEC.md` is the source of truth for behavior.

---

*Generated API docs are rebuilt from source — see `scripts/` for the
generators (`gendocs_go.py`, `cdct.py`).*
