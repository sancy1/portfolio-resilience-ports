"""CDCT — Consumer-Driven Contract Testing for documentation snippets.

Extracts fenced code blocks from the per-language READMEs and verifies they
still compile/run against the actual library code:

  python     -> compile() + exec with stubs (PYTHONPATH=python/src)
  typescript -> tsc --noEmit against src/index.ts
  go         -> full programs: `go build` in a scratch module with a replace
                directive; fragments: `gofmt -e` syntax check
  java       -> syntax scan only (READMEs contain no java snippets today)

Usage:
    python scripts/cdct.py            # all languages
    python scripts/cdct.py python     # one language
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FENCE_RE = re.compile(r"```(\w+)?\n(.*?)```", re.DOTALL)


def extract_snippets(md_path: Path, lang: str) -> list[str]:
    """Return code blocks whose fence language matches ``lang``."""
    text = md_path.read_text(encoding="utf-8")
    return [m.group(2) for m in FENCE_RE.finditer(text) if m.group(1) == lang]


def readmes(lang_dir: str) -> list[Path]:
    """Per-language READMEs plus the root README (its snippets are
    language-tagged, so each checker only picks up its own blocks)."""
    d = ROOT / lang_dir
    files = sorted(d.glob("*.md")) if d.is_dir() else []
    root_readme = ROOT / "README.md"
    if root_readme.exists():
        files.insert(0, root_readme)
    return files


# ---------------------------------------------------------------------------
# Python
# ---------------------------------------------------------------------------

PY_STUBS = """
async def call_downstream_api():
    return "stub"

# Placeholder layer objects for pipeline-composition doc snippets.
rate_limiter = bulkhead = hedging = retry = circuit = timeout = object()
is_production = True
"""


def check_python() -> list[str]:
    failures: list[str] = []
    snippets = []
    for md in readmes("python"):
        for i, code in enumerate(extract_snippets(md, "python")):
            snippets.append((md, i, code))
    if not snippets:
        return ["python: no ```python snippets found"]

    env = {"__name__": "__main__"}
    for md, i, code in snippets:
        label = f"{md.name}#{i}"
        try:
            compile(code, label, "exec")
        except SyntaxError as e:
            failures.append(f"python {label}: SyntaxError: {e}")
            continue
        try:
            exec(compile(code, label, "exec"), {**env, **_stub_ns()})
        except Exception as e:  # noqa: BLE001 - report any runtime failure
            failures.append(f"python {label}: {type(e).__name__}: {e}")
    return failures


def _stub_ns() -> dict:
    ns: dict = {}
    exec(PY_STUBS, ns)
    return ns


# ---------------------------------------------------------------------------
# TypeScript
# ---------------------------------------------------------------------------

TS_STUBS = """
async function callDownstreamAPI(): Promise<string> { return "stub"; }
"""


def check_typescript() -> list[str]:
    snippets = []
    for md in readmes("typescript"):
        for i, code in enumerate(extract_snippets(md, "ts")):
            snippets.append((md, i, code))
    if not snippets:
        return ["typescript: no ```ts snippets found"]

    ts_dir = ROOT / "typescript"
    # One file per snippet: files with import/export are modules, so their
    # top-level declarations don't collide across snippets.
    snippet_files: list[Path] = []
    try:
        for n, (_, _, code) in enumerate(snippets):
            body = code.replace(
                'from "@portfolio-resilience/core"', 'from "./src/index.js"'
            )
            f = ts_dir / f"cdct-snippet-{n}.ts"
            f.write_text(TS_STUBS + "\n" + body, encoding="utf-8")
            snippet_files.append(f)
        npx = shutil.which("npx") or shutil.which("npx.cmd") or "npx"
        proc = subprocess.run(
            [
                npx,
                "tsc",
                "--noEmit",
                "--strict",
                "--skipLibCheck",
                "--module",
                "nodenext",
                "--moduleResolution",
                "nodenext",
                "--target",
                "es2022",
                "--lib",
                "es2022,dom",
                "--types",
                "node",
                *[f.name for f in snippet_files],
            ],
            cwd=ts_dir,
            capture_output=True,
            text=True,
            timeout=180,
        )
        if proc.returncode != 0:
            return [f"typescript tsc: {proc.stderr.strip() or proc.stdout.strip()}"]
        return []
    finally:
        for f in snippet_files:
            f.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Go
# ---------------------------------------------------------------------------

GO_STUBS = """
func callDownstreamAPI(ctx context.Context) (any, error) { return nil, nil }
"""


def check_go() -> list[str]:
    snippets = []
    for md in readmes("go"):
        for i, code in enumerate(extract_snippets(md, "go")):
            snippets.append((md, i, code))
    if not snippets:
        return ["go: no ```go snippets found"]

    failures: list[str] = []
    programs: list[tuple[str, str]] = []  # (label, code)
    fragments: list[tuple[str, str]] = []
    for md, i, code in snippets:
        label = f"{md.name}#{i}"
        if re.search(r"^package\s+\w+", code, re.MULTILINE):
            programs.append((label, code))
        else:
            fragments.append((label, code))

    # Fragments: syntax check via gofmt -e.
    for label, code in fragments:
        proc = subprocess.run(
            ["gofmt", "-e"],
            input=code,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            failures.append(f"go {label}: gofmt: {proc.stderr.strip()}")

    # Full programs: build in a scratch module with a replace directive.
    for label, code in programs:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            (tdp / "go.mod").write_text(
                "module cdctcheck\n\ngo 1.21\n\n"
                "require github.com/sancy1/portfolio-resilience-ports/go v0.0.0\n\n"
                "replace github.com/sancy1/portfolio-resilience-ports/go => "
                + str(ROOT / "go").replace("\\", "/")
                + "\n",
                encoding="utf-8",
            )
            # Stubs go at the end — the package clause must stay first.
            src = code + "\n" + GO_STUBS
            # Ensure required imports for stubs.
            if "context.Context" in src and '"context"' not in src:
                src = src.replace("import (", 'import (\n\t"context"', 1)
            (tdp / "main.go").write_text(src, encoding="utf-8")
            proc = subprocess.run(
                ["go", "build", "-o", "cdctcheck.exe", "."],
                cwd=td,
                capture_output=True,
                text=True,
                timeout=300,
            )
            if proc.returncode != 0:
                failures.append(f"go {label}: build: {proc.stderr.strip()}")
    return failures


# ---------------------------------------------------------------------------
# Java
# ---------------------------------------------------------------------------


JAVA_STUB = '    private static String callDownstreamAPI() { return "stub"; }\n'


def check_java() -> list[str]:
    snippets = []
    for md in readmes("java"):
        for i, code in enumerate(extract_snippets(md, "java")):
            snippets.append((md, i, code))
    if not snippets:
        return []  # no java snippets documented — nothing to check

    java_dir = ROOT / "java"
    main_sources = sorted((java_dir / "src" / "main" / "java").rglob("*.java"))
    failures: list[str] = []
    for md, i, code in snippets:
        label = f"{md.name}#{i}"
        src = code
        if "callDownstreamAPI" in src:
            # Inject a stub method before the class's final closing brace.
            idx = src.rstrip().rfind("}")
            if idx == -1:
                failures.append(f"java {label}: cannot locate class body end")
                continue
            src = src[:idx] + JAVA_STUB + src[idx:]
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            (tdp / "Example.java").write_text(src, encoding="utf-8")
            cmd = ["javac", "-d", str(tdp / "classes")]
            cmd += [str(p) for p in main_sources]
            cmd.append(str(tdp / "Example.java"))
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            if proc.returncode != 0:
                failures.append(f"java {label}: javac: {proc.stderr.strip()[:2000]}")
    return failures


CHECKERS = {
    "python": check_python,
    "typescript": check_typescript,
    "go": check_go,
    "java": check_java,
}


def main() -> int:
    targets = sys.argv[1:] or list(CHECKERS)
    total_failures = 0
    for name in targets:
        checker = CHECKERS.get(name)
        if checker is None:
            print(f"unknown language: {name}")
            return 2
        failures = checker()
        if failures:
            total_failures += len(failures)
            for f in failures:
                print(f"FAIL {f}")
        else:
            print(f"PASS {name}: all doc snippets verified")
    return 1 if total_failures else 0


if __name__ == "__main__":
    sys.exit(main())
