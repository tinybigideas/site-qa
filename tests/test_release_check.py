"""Tests for scripts/release_check.py."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "release_check.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("release_check", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


rc = _load()


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=900,
    )


@pytest.mark.skipif(
    os.environ.get("SITE_QA_IN_RELEASE_CHECK") == "1",
    reason="avoid recursive release_check -> pytest -> release_check",
)
def test_release_check_passes_on_real_repo_allow_dirty() -> None:
    proc = _run("--allow-dirty", "--json")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    data = json.loads(proc.stdout)
    assert data["passed"] is True
    names = {c["name"] for c in data["checks"]}
    assert {"ruff", "mypy", "pytest", "file:LICENSE", "file:SKILL.md", "file:CHANGELOG.md"} <= names
    assert "gallery:docs/qa_gallery.html" in names
    assert all(c["passed"] for c in data["checks"])


@pytest.mark.skipif(
    os.environ.get("SITE_QA_IN_RELEASE_CHECK") == "1",
    reason="avoid recursive release_check -> pytest -> release_check",
)
def test_release_check_clean_mode_reports_git_state() -> None:
    proc = _run("--json")
    data = json.loads(proc.stdout)
    git_check = next(c for c in data["checks"] if c["name"] == "git:clean")
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=REPO, capture_output=True, text=True, check=False
    )
    if status.returncode != 0:
        pytest.skip("not a git checkout")
    clean = status.stdout.strip() == ""
    assert git_check["passed"] is clean
    others_ok = all(c["passed"] for c in data["checks"] if c["name"] != "git:clean")
    assert proc.returncode == (0 if clean and others_ok else 1)


def _fixture_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    shutil.copy(REPO / "docs" / "qa_gallery.html", root / "docs" / "qa_gallery.html")
    return root


def test_gallery_on_real_repo_passes() -> None:
    outcome = rc.check_gallery(REPO)
    assert outcome.passed, outcome.detail


def test_planted_cdn_link_is_caught(tmp_path: Path) -> None:
    root = _fixture_repo(tmp_path)
    gallery = root / "docs" / "qa_gallery.html"
    html = gallery.read_text(encoding="utf-8")
    planted = html.replace(
        "</head>", '<link rel="stylesheet" href="https://cdn.example.com/x.css">\n</head>', 1
    )
    assert planted != html
    gallery.write_text(planted, encoding="utf-8")
    outcome = rc.check_gallery(root)
    assert not outcome.passed
    assert "external CDN" in outcome.detail


def test_planted_cdn_script_is_caught(tmp_path: Path) -> None:
    root = _fixture_repo(tmp_path)
    gallery = root / "docs" / "qa_gallery.html"
    html = gallery.read_text(encoding="utf-8")
    gallery.write_text(
        html.replace("</body>", '<script src="https://unpkg.com/lib.js"></script>\n</body>', 1),
        encoding="utf-8",
    )
    outcome = rc.check_gallery(root)
    assert not outcome.passed
    assert "external CDN" in outcome.detail


@pytest.mark.parametrize("needle", ["tel:" + "0" * 11, "craigthomas" + ".co" + ".uk"])
def test_planted_privacy_string_is_caught(tmp_path: Path, needle: str) -> None:
    root = _fixture_repo(tmp_path)
    gallery = root / "docs" / "qa_gallery.html"
    html = gallery.read_text(encoding="utf-8")
    gallery.write_text(html.replace("</footer>", f"<span>{needle}</span></footer>", 1), "utf-8")
    outcome = rc.check_gallery(root)
    assert not outcome.passed
    assert "privacy" in outcome.detail or "phone" in outcome.detail


def test_broken_html_is_caught(tmp_path: Path) -> None:
    root = _fixture_repo(tmp_path)
    gallery = root / "docs" / "qa_gallery.html"
    html = gallery.read_text(encoding="utf-8")
    gallery.write_text(html.replace("</main>", "", 1), encoding="utf-8")
    outcome = rc.check_gallery(root)
    assert not outcome.passed
    assert "unclosed" in outcome.detail or "closes while" in outcome.detail


def test_missing_gallery_is_caught(tmp_path: Path) -> None:
    outcome = rc.check_gallery(tmp_path)
    assert not outcome.passed
    assert outcome.detail == "missing"


def test_credit_link_to_craig_thomas_page_is_allowed(tmp_path: Path) -> None:
    root = _fixture_repo(tmp_path)
    outcome = rc.check_gallery(root)
    assert outcome.passed, outcome.detail
    assert "https://tinybigideas.com/craig-thomas" in (
        root / "docs" / "qa_gallery.html"
    ).read_text(encoding="utf-8")
