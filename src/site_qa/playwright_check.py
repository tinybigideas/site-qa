"""Optional Playwright checks: desktop/mobile screenshots, overflow, console errors."""

from __future__ import annotations

import importlib
import re
import shutil
import urllib.parse
from pathlib import Path
from typing import Any

from site_qa.models import CheckResult

DESKTOP_VIEWPORT = {"width": 1440, "height": 900}
MOBILE_VIEWPORT = {"width": 390, "height": 844}


def detect_browser_executable(override: str | None = None) -> str | None:
    """Return a system Chrome/Chromium path, or None to use Playwright's bundled browser."""
    if override:
        return override
    for candidate in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def slug_from_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    raw = f"{parsed.netloc}{parsed.path}".strip("/") or "page"
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", raw).strip("_")[:64] or "page"


def run_playwright_visual_check(
    url: str,
    *,
    screenshot_dir: Path,
    timeout_s: float = 20.0,
    browser_executable: str | None = None,
) -> CheckResult:
    """Capture desktop (1440x900) and mobile (390x844) views and check for problems.

    Fails (without crashing) when Playwright is not installed.
    """
    try:
        pw_mod: Any = importlib.import_module("playwright.sync_api")
    except Exception as exc:
        return CheckResult(
            name="playwright_visual",
            passed=False,
            severity="error",
            summary=(
                "Playwright is not installed (install with: pip install 'site-qa[playwright]' "
                "&& playwright install chromium)"
            ),
            details={"available": False, "error": f"{type(exc).__name__}: {exc}"},
        )

    screenshot_dir.mkdir(parents=True, exist_ok=True)
    slug = slug_from_url(url)
    desktop_shot = screenshot_dir / f"{slug}_desktop_1440x900.png"
    mobile_shot = screenshot_dir / f"{slug}_mobile_390x844.png"

    console_errors: list[str] = []
    page_errors: list[str] = []
    desktop_timing: dict[str, float] = {}
    mobile_overflow = False
    mobile_scroll_width = 0
    mobile_inner_width = MOBILE_VIEWPORT["width"]

    exec_path = detect_browser_executable(browser_executable)
    launch_kwargs: dict[str, Any] = {
        "headless": True,
        "args": ["--no-sandbox", "--disable-dev-shm-usage"],
    }
    if exec_path:
        launch_kwargs["executable_path"] = exec_path
    timeout_ms = int(timeout_s * 1000)

    def _console(prefix: str) -> Any:
        def handler(msg: Any) -> None:
            if msg.type == "error":
                loc = getattr(msg, "location", None)
                loc_url = loc.get("url") if isinstance(loc, dict) else ""
                suffix = f" ({loc_url})" if loc_url else ""
                console_errors.append(f"[{prefix}] {msg.text}{suffix}")

        return handler

    def _pageerror(prefix: str) -> Any:
        def handler(err: Any) -> None:
            page_errors.append(f"[{prefix}] {err}")

        return handler

    try:
        with pw_mod.sync_playwright() as p:
            browser = p.chromium.launch(**launch_kwargs)
            try:
                ctx_d = browser.new_context(viewport=dict(DESKTOP_VIEWPORT))
                page_d = ctx_d.new_page()
                page_d.on("console", _console("desktop"))
                page_d.on("pageerror", _pageerror("desktop"))
                page_d.goto(url, wait_until="load", timeout=timeout_ms)
                nav_raw: Any = page_d.evaluate(
                    "() => { const n = performance.getEntriesByType('navigation')[0]; "
                    "return n ? { domContentLoadedMs: Math.round(n.domContentLoadedEventEnd), "
                    "loadMs: Math.round(n.loadEventEnd) } : {}; }"
                )
                if isinstance(nav_raw, dict):
                    desktop_timing = {
                        str(k): float(v) for k, v in nav_raw.items() if isinstance(v, (int, float))
                    }
                page_d.screenshot(path=str(desktop_shot), full_page=True)
                ctx_d.close()

                ctx_m = browser.new_context(
                    viewport=dict(MOBILE_VIEWPORT),
                    is_mobile=True,
                    has_touch=True,
                )
                page_m = ctx_m.new_page()
                page_m.on("console", _console("mobile"))
                page_m.on("pageerror", _pageerror("mobile"))
                page_m.goto(url, wait_until="load", timeout=timeout_ms)
                ov_raw: Any = page_m.evaluate(
                    "() => ({ scrollWidth: document.documentElement.scrollWidth, "
                    "innerWidth: window.innerWidth })"
                )
                if isinstance(ov_raw, dict):
                    mobile_scroll_width = int(ov_raw.get("scrollWidth", 0))
                    mobile_inner_width = int(ov_raw.get("innerWidth", MOBILE_VIEWPORT["width"]))
                    mobile_overflow = mobile_scroll_width > mobile_inner_width
                page_m.screenshot(path=str(mobile_shot), full_page=True)
                ctx_m.close()
            finally:
                browser.close()
    except Exception as exc:
        return CheckResult(
            name="playwright_visual",
            passed=False,
            severity="error",
            summary=f"Playwright execution failed: {type(exc).__name__}: {exc}",
            details={
                "available": True,
                "executable_path": exec_path,
                "error": f"{type(exc).__name__}: {exc}",
            },
        )

    issues: list[str] = []
    if console_errors:
        issues.append(f"{len(console_errors)} console error(s)")
    if page_errors:
        issues.append(f"{len(page_errors)} uncaught page error(s)")
    if mobile_overflow:
        issues.append(
            f"mobile horizontal overflow ({mobile_scroll_width}px > {mobile_inner_width}px)"
        )

    dcl = desktop_timing.get("domContentLoadedMs", 0.0)
    load_ms = desktop_timing.get("loadMs", 0.0)
    summary = (
        f"Desktop+mobile screenshots OK; DCL={dcl:.0f}ms, load={load_ms:.0f}ms; "
        "0 console/page errors; 0 mobile overflow"
        if not issues
        else "; ".join(issues)
    )
    return CheckResult(
        name="playwright_visual",
        passed=not issues,
        severity="error",
        summary=summary,
        details={
            "available": True,
            "executable_path": exec_path,
            "desktop_screenshot": str(desktop_shot),
            "mobile_screenshot": str(mobile_shot),
            "desktop_timing": desktop_timing,
            "mobile_scroll_width": mobile_scroll_width,
            "mobile_inner_width": mobile_inner_width,
            "mobile_horizontal_overflow": mobile_overflow,
            "console_errors": console_errors,
            "page_errors": page_errors,
        },
    )
