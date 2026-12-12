"""Convert the Markdown draft to the reStructuredText layout used by PEP 12.

The Markdown file is the working copy; this script keeps the `.rst` twin in
sync. It understands only the subset of Markdown used by the draft (headings,
fenced code blocks, bullets, numbered lists, inline code, italic paragraphs,
and a metadata table that the PEP header replaces).

Usage::

    python tools/md2rst.py pep-type-functions-draft.md pep-type-functions-draft.rst

Validate the result with::

    uv run --with docutils --with pygments python -m docutils --report=2 \
        pep-type-functions-draft.rst /tmp/pep.html
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

HEADER = """PEP: 9999
Title: Declarative Type Functions
Author: yinbailiang <yinbailiang@foxmail.com>
Sponsor: TODO (a core developer willing to sponsor this PEP)
Discussions-To: TODO (thread on discuss.python.org)
Status: Draft
Type: Standards Track
Requires: 747
Created: 13-Dec-2026
Python-Version: 3.16
Post-History: TODO
Content-Type: text/x-rst

"""

INLINE_CODE = re.compile(r"`([^`]+)`")
LIST_ITEM = re.compile(r"^(\s*)(\* |- |\d+\. )")


def inline(text: str) -> str:
    """Markdown inline code to a reST inline literal."""
    return INLINE_CODE.sub(lambda m: f"``{m.group(1)}``", text)


def clean_title(title: str) -> str:
    title = re.sub(r"^PEP\s*\d+\s*[—-]\s*", "", title)
    return title.replace("`", "")


def join_inline_code(lines: list[str]) -> list[str]:
    """Markdown lets a code span wrap a line; reST does not, so join them."""
    out: list[str] = []
    i = 0
    while i < len(lines):
        if lines[i].startswith("```"):
            out.append(lines[i])
            i += 1
            continue
        parts = [lines[i]]
        while sum(p.count("`") for p in parts) % 2 and i + 1 < len(lines):
            i += 1
            if lines[i].startswith("```"):
                break
            parts.append(lines[i].strip())
        out.append(" ".join(parts))
        i += 1
    return out


def convert(source: str) -> str:
    lines = join_inline_code(source.splitlines())
    out: list[str] = []
    title: str | None = None
    in_code = False
    in_table = False
    indent = " " * 4

    def emit(text: str) -> None:
        # reST wants a blank line between a paragraph and the list after it.
        if LIST_ITEM.match(text) and out and out[-1].strip():
            out.append("")
        out.append(text)

    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            if not in_code:
                out.append(".. code-block:: python")
                out.append("")
                in_code = True
            else:
                in_code = False
            i += 1
            continue
        if in_code:
            out.append(f"{indent}{line}" if line.strip() else "")
            i += 1
            continue
        if line.startswith("|"):
            in_table = True
            i += 1
            continue
        if in_table:  # a table block ended; the PEP header carries that data
            in_table = False
        if line.startswith("# "):
            title = line[2:].strip()
            i += 1
            continue
        if line.startswith(("## ", "### ")):
            level = line[: line.index(" ")]
            text = line[len(level) + 1 :].strip()
            out.append("")
            out.append(text)
            out.append(("-" if level == "##" else "~") * len(text))
            i += 1
            continue
        if line.startswith("*") and not line.startswith(("* ", "**")):
            block: list[str] = []
            j = i
            while (
                j < len(lines)
                and lines[j].strip()
                and not lines[j].startswith(("#", "|", "```"))
            ):
                block.append(lines[j].strip())
                j += 1
            if block and block[-1].endswith("*"):
                text = " ".join(block).strip("*")
                out.append(".. note::")
                out.append("")
                out.append(f"{indent}{inline(text)}")
                i = j
                continue
        emit(inline(line))
        i += 1

    body = "\n".join(out).strip("\n")
    header = HEADER
    if title:
        header = header.replace(
            "Title: Declarative Type Functions", f"Title: {clean_title(title)}"
        )
    return header + body + "\n"


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    source = Path(sys.argv[1])
    target = Path(sys.argv[2])
    target.write_text(convert(source.read_text(encoding="utf-8")), encoding="utf-8")
    print(f"wrote {target} ({len(target.read_text(encoding='utf-8').splitlines())} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
