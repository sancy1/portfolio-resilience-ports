# scripts/

Repo tooling: contract tests and documentation generators.

## `cdct.py` — Consumer-Driven Contract Testing for docs

Extracts fenced code blocks from the root `README.md` and every
per-language `README.md`, then verifies each snippet against the real
library code:

| Language | Check |
|----------|-------|
| Python | `compile()` + `exec` with stubs (`PYTHONPATH=python/src`) |
| TypeScript | one file per snippet → `tsc --noEmit --strict` |
| Go | full programs → `go build` in a scratch module (`replace` directive); fragments → `gofmt -e` |
| Java | `javac` against all `src/main/java` sources |

```sh
PYTHONPATH=python/src python scripts/cdct.py          # all languages
python scripts/cdct.py python                        # one language
```

Run in CI (`.github/workflows/ci.yml`, `cdct` job).

## `gendocs_go.py` — Go API reference

Go has no static-site doc generator, so this renders `go doc -all` into
Markdown at `docs/api/go/index.md` (GitHub Pages renders it natively).

```sh
python scripts/gendocs_go.py
```

## API doc generators (run from repo root)

```sh
# Python — pdoc (pip install pdoc)
PYTHONPATH=python/src pdoc portfolio_resilience -o docs/api/python

# TypeScript — typedoc (devDependency of typescript/)
cd typescript && npx typedoc --entryPoints src/index.ts --out ../docs/api/typescript && cd ..

# Java — javadoc (JDK 21+)
cd java && javadoc -quiet -d ../docs/api/java -sourcepath src/main/java \
  io.github.sancy1.portfolioresilience io.github.sancy1.portfolioresilience.http && cd ..

# Go — see gendocs_go.py above
```

All output lands under `docs/api/`, which `.gitattributes` marks as
`linguist-generated linguist-documentation` — excluded from the GitHub
language bar.
