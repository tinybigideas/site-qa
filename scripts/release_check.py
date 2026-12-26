#!/usr/bin/env python3
"""One-command release preflight for site-qa.

Runs deterministic checks and exits 0 only if every check passes:

1. ruff check reports no errors
2. mypy --strict src reports no errors
3. pytest -q passes
4. MIT LICENSE is present and non-empty
5. SKILL.md and CHANGELOG.md are present and non-empty
6. docs/qa_gallery.html is present, valid HTML, loads no external CDN assets,
   and contains no forbidden privacy strings
7. git status --porcelain is clean (skip with --allow-dirty)

Usage:
    python scripts/release_check.py
    python scripts/release_check.py --json
    python scripts/release_check.py --allow-dirty
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GALLERY = Path("docs/qa_gallery.html")
IN_RELEASE_CHECK = "SITE_QA_IN_RELEASE_CHECK"

# The second domain is joined at runtime so this file does not itself contain it.
FORBIDDEN_PRIVACY = ("tel:", "craigthomas" + ".co" + ".uk")
# UK-style phone numbers such as +44..., 029..., 07...
PHONE_RE = re.compile(r"(?:\+44\s?\(?\d|\b0\d{2,4}[\s-]?\d{3}[\s-]?\d{3,4}\b)")

VOID_ELEMENTS = frozenset(
    {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }
)
EXTERNAL_RE = re.compile(r"^(?:https?:)?//", re.IGNORECASE)
EXTERNAL_TAG_RE = re.compile(
    r"<(script|link)\b[^>]*?\b(?:src|href)\s*=\s*[\"']?\s*(?:https?:)?//",
    re.IGNORECASE,
)
CSS_EXTERNAL_RE = re.compile(r"url\(\s*[\"']?\s*(?:https?:)?//", re.IGNORECASE)


@dataclass
class CheckOutcome:
    name: str
    passed: bool
    detail: str


def _tool_command(tool: str) -> list[str] | None:
    """Find a way to run tool: current interpreter, its bin dir, repo venv, then PATH."""
    if importlib.util.find_spec(tool) is not None:
        return [sys.executable, "-m", tool]
    candidates = [
        Path(sys.executable).resolve().parent / tool,
        REPO_ROOT / ".venv" / "bin" / tool,
    ]
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return [str(candidate)]
    found = shutil.which(tool)
    return [found] if found else None


def _run(cmd: list[str], root: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env[IN_RELEASE_CHECK] = "1"
    src = root / "src"
    if src.is_dir():
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(src) + (os.pathsep + existing if existing else "")
    return subprocess.run(
        cmd, cwd=root, env=env, capture_output=True, text=True, check=False, timeout=900
    )


def _tail(text: str, lines: int = 3) -> str:
    parts = [line for line in text.strip().splitlines() if line.strip()]
    return " | ".join(parts[-lines:]) if parts else "(no output)"


def check_tool(tool: str, args: list[str], root: Path, name: str) -> CheckOutcome:
    cmd = _tool_command(tool)
    if cmd is None:
        return CheckOutcome(name, False, f"{tool} not found")
    proc = _run([*cmd, *args], root)
    output = proc.stdout + proc.stderr
    return CheckOutcome(name, proc.returncode == 0, f"exit {proc.returncode}: {_tail(output)}")


def check_pytest(root: Path) -> CheckOutcome:
    cmd = _tool_command("pytest")
    if cmd is None:
        return CheckOutcome("pytest", False, "pytest not found")
    proc = _run([*cmd, "-q", "-o", "addopts=", "-p", "no:cacheprovider"], root)
    output = proc.stdout + proc.stderr
    summary = ""
    for line in reversed(output.strip().splitlines()):
        if re.search(r"\b\d+ (passed|failed|error|errors|skipped)\b", line):
            summary = line.strip()
            break
    detail = f"exit {proc.returncode}: {summary or _tail(output)}"
    if proc.returncode != 0:
        return CheckOutcome("pytest", False, detail)
    if re.search(r"\b\d+ (failed|errors?)\b", summary):
        return CheckOutcome("pytest", False, detail)
    if not re.search(r"\b\d+ passed\b", summary):
        return CheckOutcome("pytest", False, f"no passing tests reported: {detail}")
    return CheckOutcome("pytest", True, detail)


def _non_empty_file(root: Path, rel: str, must_contain: str | None = None) -> CheckOutcome:
    path = root / rel
    name = f"file:{rel}"
    if not path.is_file():
        return CheckOutcome(name, False, "missing")
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.strip():
        return CheckOutcome(name, False, "empty")
    if must_contain and must_contain.lower() not in text.lower():
        return CheckOutcome(name, False, f"does not mention {must_contain!r}")
    return CheckOutcome(name, True, f"{len(text.encode('utf-8'))} bytes")


class _GalleryParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.errors: list[str] = []
        self.external_assets: list[str] = []
        self.seen: set[str] = set()
        self.has_doctype = False

    def handle_decl(self, decl: str) -> None:
        if decl.lower().startswith("doctype html"):
            self.has_doctype = True

    def _inspect_asset(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        src = attr_map.get("src", "").strip()
        href = attr_map.get("href", "").strip()
        if tag == "script" and EXTERNAL_RE.match(src):
            self.external_assets.append(f"<script src={src!r}>")
        if tag == "link" and EXTERNAL_RE.match(href):
            self.external_assets.append(f"<link href={href!r}>")
        if tag in {"img", "iframe", "source", "video", "audio"} and EXTERNAL_RE.match(src):
            self.external_assets.append(f"<{tag} src={src!r}>")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        self.seen.add(tag)
        self._inspect_asset(tag, attrs)
        if tag not in VOID_ELEMENTS:
            self.stack.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        self.seen.add(tag)
        self._inspect_asset(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in VOID_ELEMENTS:
            return
        if not self.stack:
            self.errors.append(f"unexpected </{tag}>")
            return
        if self.stack[-1] != tag:
            self.errors.append(f"</{tag}> closes while <{self.stack[-1]}> is open")
            if tag in self.stack:
                while self.stack and self.stack[-1] != tag:
                    self.stack.pop()
                self.stack.pop()
            return
        self.stack.pop()


def check_gallery(root: Path) -> CheckOutcome:
    name = f"gallery:{GALLERY.as_posix()}"
    path = root / GALLERY
    if not path.is_file():
        return CheckOutcome(name, False, "missing")
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.strip():
        return CheckOutcome(name, False, "empty")

    problems: list[str] = []
    parser = _GalleryParser()
    parser.feed(text)
    parser.close()
    if not parser.has_doctype:
        problems.append("missing <!DOCTYPE html>")
    for required in ("html", "head", "body", "title"):
        if required not in parser.seen:
            problems.append(f"missing <{required}>")
    problems.extend(parser.errors)
    if parser.stack:
        problems.append("unclosed tags: " + ", ".join(f"<{t}>" for t in parser.stack))
    if parser.external_assets:
        problems.append("external CDN assets: " + ", ".join(parser.external_assets))
    elif EXTERNAL_TAG_RE.search(text):
        problems.append("external CDN asset in <script> or <link>")

    lowered = text.lower()
    for needle in FORBIDDEN_PRIVACY:
        if needle in lowered:
            problems.append(f"forbidden privacy string {needle!r}")
    if PHONE_RE.search(text):
        problems.append("possible phone number")
    if "@import" in lowered or CSS_EXTERNAL_RE.search(text):
        problems.append("external CSS resource")

    if problems:
        return CheckOutcome(name, False, "; ".join(problems))
    return CheckOutcome(
        name, True, "valid HTML, no external CDN assets, no forbidden privacy strings"
    )


def check_git_clean(root: Path, allow_dirty: bool) -> CheckOutcome:
    name = "git:clean"
    if allow_dirty:
        return CheckOutcome(name, True, "skipped (--allow-dirty)")
    if shutil.which("git") is None:
        return CheckOutcome(name, False, "git not found")
    proc = _run(["git", "status", "--porcelain"], root)
    if proc.returncode != 0:
        return CheckOutcome(name, False, f"git status failed: {_tail(proc.stderr)}")
    dirty = proc.stdout.strip()
    if dirty:
        return CheckOutcome(name, False, "dirty tree: " + " | ".join(dirty.splitlines()))
    return CheckOutcome(name, True, "working tree clean")


def run_checks(root: Path, allow_dirty: bool) -> list[CheckOutcome]:
    return [
        check_tool("ruff", ["check", "."], root, "ruff"),
        check_tool("mypy", ["--strict", "src"], root, "mypy"),
        check_pytest(root),
        _non_empty_file(root, "LICENSE", "MIT License"),
        _non_empty_file(root, "SKILL.md"),
        _non_empty_file(root, "CHANGELOG.md"),
        check_gallery(root),
        check_git_clean(root, allow_dirty),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="site-qa release preflight")
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    parser.add_argument(
        "--allow-dirty", action="store_true", help="do not fail on an unclean git tree"
    )
    parser.add_argument(
        "--root", type=Path, default=REPO_ROOT, help="repository root (default: this checkout)"
    )
    args = parser.parse_args(argv)
    root: Path = args.root.resolve()

    outcomes = run_checks(root, args.allow_dirty)
    ok = all(o.passed for o in outcomes)
    passed_count = sum(o.passed for o in outcomes)
    if args.json:
        payload = {"passed": ok, "root": str(root), "checks": [asdict(o) for o in outcomes]}
        print(json.dumps(payload, indent=2))
    else:
        for o in outcomes:
            print(f"[{'PASS' if o.passed else 'FAIL'}] {o.name}: {o.detail}")
        print(f"release_check: {'PASS' if ok else 'FAIL'} ({passed_count}/{len(outcomes)} passed)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
