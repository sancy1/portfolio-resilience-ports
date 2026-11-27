"""Generate Markdown API docs for the Go port from `go doc`.

Go has no maintained static-site generator, so we emit a Markdown
reference under docs/api/go/ that GitHub Pages renders natively.

Usage: python scripts/gendocs_go.py
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GO_DIR = ROOT / "go"
OUT_DIR = ROOT / "docs" / "api" / "go"

DECL_RE = re.compile(r"^(func|type|var|const)\s+(\w+)")


def main() -> int:
    proc = subprocess.run(
        ["go", "doc", "-all", "."],
        cwd=GO_DIR,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    text = proc.stdout

    # Split into declaration blocks: a decl starts at column 0 with
    # func/type/var/const; doc comments follow indented.
    lines = text.splitlines()
    blocks: list[tuple[str, str, str]] = []  # (kind, name, body)
    cur_kind = cur_name = ""
    cur: list[str] = []
    for line in lines:
        m = DECL_RE.match(line)
        if m:
            if cur_name:
                blocks.append((cur_kind, cur_name, "\n".join(cur).strip()))
            cur_kind, cur_name, cur = m.group(1), m.group(2), [line]
        elif cur_name:
            cur.append(line)
    if cur_name:
        blocks.append((cur_kind, cur_name, "\n".join(cur).strip()))

    # Package doc comment = everything before the first declaration.
    first_decl = next(
        (i for i, l in enumerate(lines) if DECL_RE.match(l)), len(lines)
    )
    pkg_doc = "\n".join(lines[:first_decl]).strip()

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    index = [
        "# Portfolio.Resilience — Go API Reference",
        "",
        "Auto-generated from `go doc -all` by `scripts/gendocs_go.py`.",
        "Module: `github.com/sancy1/portfolio-resilience`",
        "",
        "## Package documentation",
        "",
        "```go",
        pkg_doc,
        "```",
        "",
        "## Index",
        "",
    ]
    for kind, name, _ in blocks:
        anchor = name.lower()
        index.append(f"- [`{name}`](#{anchor}) — {kind}")
    index.append("")

    for kind, name, body in blocks:
        index += [
            f'<a id="{name.lower()}"></a>',
            f"## `{name}`",
            "",
            f"*{kind}*",
            "",
            "```go",
            body,
            "```",
            "",
        ]

    (OUT_DIR / "index.md").write_text("\n".join(index), encoding="utf-8")
    print(f"wrote {OUT_DIR / 'index.md'} ({len(blocks)} declarations)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
