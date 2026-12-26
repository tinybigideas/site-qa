from __future__ import annotations

import importlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from site_qa.checker import run_qa
from site_qa.models import EXIT_FAIL, EXIT_PASS
from site_qa.playwright_check import detect_browser_executable, slug_from_url


def test_missing_playwright_fails_gracefully(
    local_server: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _raise_missing(name: str) -> object:
        raise ModuleNotFoundError(f"No module named '{name}'")

    monkeypatch.setattr(importlib, "import_module", _raise_missing)
    report = run_qa(
        f"{local_server}/clean", enable_playwright=True, screenshot_dir=tmp_path / "shots"
    )
    assert report.exit_code == EXIT_FAIL
    pw = [c for c in report.checks if c.name == "playwright_visual"]
    assert len(pw) == 1
    assert pw[0].passed is False
    assert pw[0].details["available"] is False
    assert "not installed" in pw[0].summary


class _FakePage:
    def __init__(self, overflow: bool, console_error: bool) -> None:
        self._overflow = overflow
        self._console_error = console_error
        self._handlers: dict[str, object] = {}

    def on(self, event: str, cb: object) -> None:
        self._handlers[event] = cb

    def goto(self, url: str, wait_until: str, timeout: int) -> None:
        if self._console_error and "console" in self._handlers:
            cb = self._handlers["console"]
            assert callable(cb)
            cb(SimpleNamespace(type="error", text="boom"))

    def evaluate(self, script: str) -> dict[str, int]:
        if "navigation" in script:
            return {"domContentLoadedMs": 120, "loadMs": 240}
        return {"scrollWidth": 450 if self._overflow else 390, "innerWidth": 390}

    def screenshot(self, path: str, full_page: bool = True) -> None:
        Path(path).write_bytes(b"PNG_STUB")


def _fake_module(overflow: bool = False, console_error: bool = False) -> SimpleNamespace:
    class Ctx:
        def new_page(self) -> _FakePage:
            return _FakePage(overflow, console_error)

        def close(self) -> None:
            return None

    class Browser:
        def new_context(self, **kwargs: object) -> Ctx:
            return Ctx()

        def close(self) -> None:
            return None

    class Manager:
        def __enter__(self) -> SimpleNamespace:
            return SimpleNamespace(chromium=SimpleNamespace(launch=lambda **kw: Browser()))

        def __exit__(self, *args: object) -> None:
            return None

    return SimpleNamespace(sync_playwright=lambda: Manager())


def test_mocked_playwright_pass_overflow_and_console(
    local_server: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(importlib, "import_module", lambda name: _fake_module())
    ok = run_qa(f"{local_server}/clean", enable_playwright=True, screenshot_dir=tmp_path / "ok")
    assert ok.exit_code == EXIT_PASS
    pw_ok = next(c for c in ok.checks if c.name == "playwright_visual")
    assert Path(str(pw_ok.details["desktop_screenshot"])).exists()
    assert Path(str(pw_ok.details["mobile_screenshot"])).exists()

    monkeypatch.setattr(importlib, "import_module", lambda name: _fake_module(overflow=True))
    ov = run_qa(f"{local_server}/clean", enable_playwright=True, screenshot_dir=tmp_path / "ov")
    assert ov.exit_code == EXIT_FAIL
    assert (
        next(c for c in ov.checks if c.name == "playwright_visual").details[
            "mobile_horizontal_overflow"
        ]
        is True
    )

    monkeypatch.setattr(importlib, "import_module", lambda name: _fake_module(console_error=True))
    ce = run_qa(f"{local_server}/clean", enable_playwright=True, screenshot_dir=tmp_path / "ce")
    assert ce.exit_code == EXIT_FAIL
    assert next(c for c in ce.checks if c.name == "playwright_visual").details["console_errors"]


def test_slug_and_browser_detection() -> None:
    assert slug_from_url("https://example.com/") == "example_com"
    assert slug_from_url("https://example.com/a b/c") == "example_com_a_b_c"
    assert detect_browser_executable("/custom/chrome") == "/custom/chrome"
