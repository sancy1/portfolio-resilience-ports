<div align="center">

# 🛡️ Portfolio.Resilience

**Resilience pipelines for Python, TypeScript, Go & Java** — one contract,
four languages, zero compromises.

[![CI](https://github.com/sancy1/portfolio-resilience-ports/actions/workflows/ci.yml/badge.svg)](https://github.com/sancy1/portfolio-resilience-ports/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Conformance](https://img.shields.io/badge/conformance-100%25-green)](conformance/README.md)

[📖 Documentation Site](https://sancy1.github.io/portfolio-resilience-ports/) ·
[SPEC](SPEC.md) · [Features](FEATURES.md) · [Plan](PLAN.md)

</div>

---

## What is this?

A faithful multi-language port of the C# **Portfolio.Resilience** library.
Every port implements the identical contract — verified by shared,
deterministic **conformance vectors** — so behavior is the same no matter
which language you ship.

| Capability | What it gives you |
|------------|-------------------|
| 🔁 **Retry** | Exponential backoff + jitter, transient/permanent classification |
| ⚡ **Circuit breaker** | Closed / Open / Half-Open with injectable clock |
| ⏱️ **Timeout** | Per-call ceilings with linked cancellation |
| 🚦 **Rate limiter** | Token bucket · sliding window · fixed window · concurrency limit |
| 🚧 **Bulkhead** | Bounded concurrency + bounded wait queue |
| 🎯 **Hedging** | Parallel attempts, first success wins, losers cancelled |
| 🧾 **Idempotency** | Stable keys propagated across retries & hedges |
| 🔗 **Correlation** | Ambient IDs propagated via `X-Correlation-Id` |
| 💰 **Time budgets** | Absolute deadlines shared across the whole call |
| 🧼 **PCI-safe scrubbing** | PAN / CVV / SSN masked before anything is logged |

## Ports

| Language | Package | Install | Guide | API Reference |
|----------|---------|---------|-------|---------------|
| 🐍 **Python** | `portfolio-resilience` | `pip install portfolio-resilience` | [README](python/README.md) | [📄 API](https://sancy1.github.io/portfolio-resilience-ports/api/python/index.html) |
| 📘 **TypeScript** | `@portfolio-resilience/core` | `npm install @portfolio-resilience/core` | [README](typescript/README.md) | [📄 API](https://sancy1.github.io/portfolio-resilience-ports/api/typescript/index.html) |
| 🐹 **Go** | `github.com/sancy1/portfolio-resilience` | `go get github.com/sancy1/portfolio-resilience` | [README](go/README.md) | [📄 API](https://sancy1.github.io/portfolio-resilience-ports/api/go/index.md) |
| ☕ **Java** | `io.github.sancy1:portfolio-resilience` | Maven Central *(soon)* | [README](java/README.md) | [📄 API](https://sancy1.github.io/portfolio-resilience-ports/api/java/index.html) |

## Quick start

<details open>
<summary><b>Python</b></summary>

```python
import asyncio
from portfolio_resilience import (
    ResilienceExecutor, ResiliencePolicyRegistry, standard_options,
)

executor = ResilienceExecutor(registry=ResiliencePolicyRegistry(standard_options()))

async def main():
    async def call_api(token):
        return await call_downstream_api()

    async def fallback(token):
        return "cached-value"

    result = await executor.execute_async("standard", call_api, fallback=fallback)
    print(result)

asyncio.run(main())
```

</details>

<details>
<summary><b>TypeScript</b></summary>

```ts
import {
  ResilienceExecutor, ResiliencePolicyRegistry, standardOptions,
} from "@portfolio-resilience/core";

const executor = new ResilienceExecutor(new ResiliencePolicyRegistry(standardOptions()));

const result = await executor.executeAsync(
  "standard",
  async (token) => callDownstreamAPI(),
  async (token) => "cached-value",
);
```

</details>

<details>
<summary><b>Go</b></summary>

```go
package main

import (
	"context"
	"fmt"

	resilience "github.com/sancy1/portfolio-resilience"
)

func main() {
	executor := resilience.NewResilienceExecutor(resilience.ExecutorOptions{
		Registry: resilience.NewResiliencePolicyRegistry(nil, nil),
	})

	result, err := executor.Execute(context.Background(), "default",
		func(ctx context.Context) (any, error) {
			return callDownstreamAPI(ctx)
		},
		resilience.ExecuteOptions{
			Fallback: func(ctx context.Context) (any, error) {
				return "cached-value", nil
			},
		},
	)
	fmt.Println(result, err)
}
```

</details>

<details>
<summary><b>Java</b></summary>

```java
import io.github.sancy1.portfolioresilience.*;

public class Example {
    public static void main(String[] args) throws Exception {
        ResilienceExecutor executor = new ResilienceExecutor(
            new ResiliencePolicyRegistry(Options.standardOptions()),
            new Policies.CompositePolicyBuilder(),
            new ResilienceEventEmitter(Sinks.NullLogSink.getInstance()),
            new Sinks.InMemoryMetricSink(),
            new ErrorClassifier());

        String result = executor.executeAsync("standard",
            token -> callDownstreamAPI(),
            token -> "cached-value",
            null, null, new CancellationToken());
        System.out.println(result);
    }
}
```

</details>

## Documentation

- 🌐 **[Documentation site (GitHub Pages)](https://sancy1.github.io/portfolio-resilience-ports/)** — landing page + all API references
- 📘 **[SPEC.md](SPEC.md)** — the contract; spec wins over implementation
- 🗂️ **[FEATURES.md](FEATURES.md)** — isolated feature inventory (F1–F20)
- 🧪 **[conformance/](conformance/README.md)** — shared deterministic test vectors every port must pass
- 📋 **[PLAN.md](PLAN.md)** / **[PROGRESS.md](PROGRESS.md)** — roadmap & status

## Repository layout

```
├── SPEC.md / FEATURES.md / PLAN.md / PROGRESS.md
├── conformance/vectors/     # shared JSON contract vectors
├── python/                  # portfolio-resilience (PyPI)
├── typescript/              # @portfolio-resilience/core (npm)
├── go/                      # github.com/sancy1/portfolio-resilience
├── java/                    # io.github.sancy1:portfolio-resilience
├── docs/                    # GitHub Pages site + generated API docs
└── scripts/                 # cdct.py (doc-snippet tests), gendocs_go.py
```

## Quality gates

- ✅ **Conformance vectors** — 100% pass required in all 4 ports
- ✅ **CDCT** — every README code snippet is compiled/run against real code (`scripts/cdct.py`)
- ✅ **Security audit** — F-01…F-07 findings fixed with regression tests
- ✅ **Zero runtime deps** in core for all four languages

## License

[MIT](LICENSE)
