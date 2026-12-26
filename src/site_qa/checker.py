"""Core stdlib checks: HTTP status, links, mobile, meta, schema, speed, baseline."""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from site_qa import __version__
from site_qa.extra_checks import (
    audit_robots_ai,
    audit_schema_structure,
    audit_security_headers,
    fetch_response_headers,
    fetch_robots_txt,
)
from site_qa.models import EXIT_ERROR, EXIT_FAIL, EXIT_PASS, CheckResult, QAReport
from site_qa.playwright_check import run_playwright_visual_check
from site_qa.schema import validate_jsonld_blocks

USER_AGENT = f"site-qa/{__version__} (+https://github.com/tinybigideas/site-qa)"

ERROR_MARKERS: tuple[str, ...] = (
    "Uncaught ReferenceError",
    "Uncaught TypeError",
    "Fatal error:",
    "Parse error:",
    "REPLACE_BUSINESS_NAME",
    "TODO_PLACEHOLDER",
    "Lorem ipsum",
)

_SKIP_PREFIXES = ("#", "mailto:", "tel:", "javascript:", "sms:", "data:")


class PageHTMLParser(HTMLParser):
    """Collect the page facts the checks need from raw HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_title = False
        self.in_h1 = False
        self.in_jsonld = False
        self.title_parts: list[str] = []
        self.h1_list: list[str] = []
        self._current_h1: list[str] = []
        self.jsonld_blocks: list[str] = []
        self._current_jsonld: list[str] = []
        self.meta_by_name: dict[str, str] = {}
        self.meta_by_prop: dict[str, str] = {}
        self.canonicals: list[str] = []
        self.links: list[str] = []
        self.images: list[dict[str, str | None]] = []
        self.scripts: list[str] = []
        self.inline_styles: list[str] = []
        self.style_blocks: list[str] = []
        self._in_style = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): v for k, v in attrs}
        style_val = attr_map.get("style")
        if style_val:
            self.inline_styles.append(style_val)

        if t == "title":
            self.in_title = True
        elif t == "h1":
            self.in_h1 = True
            self._current_h1 = []
        elif t == "style":
            self._in_style = True
            self.style_blocks.append("")
        elif t == "meta":
            name = (attr_map.get("name") or "").lower().strip()
            prop = (attr_map.get("property") or "").lower().strip()
            content = (attr_map.get("content") or "").strip()
            if name:
                self.meta_by_name[name] = content
            if prop:
                self.meta_by_prop[prop] = content
        elif t == "link":
            rel = (attr_map.get("rel") or "").lower()
            href = (attr_map.get("href") or "").strip()
            if "canonical" in rel.split() and href:
                self.canonicals.append(href)
        elif t == "a":
            href = (attr_map.get("href") or "").strip()
            if href:
                self.links.append(href)
        elif t == "img":
            self.images.append({"src": attr_map.get("src"), "alt": attr_map.get("alt")})
        elif t == "script":
            stype = (attr_map.get("type") or "").lower().strip()
            src = (attr_map.get("src") or "").strip()
            if src:
                self.scripts.append(src)
            if stype == "application/ld+json":
                self.in_jsonld = True
                self._current_jsonld = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self.in_title = False
        elif t == "h1" and self.in_h1:
            self.in_h1 = False
            self.h1_list.append("".join(self._current_h1).strip())
        elif t == "style":
            self._in_style = False
        elif t == "script" and self.in_jsonld:
            self.in_jsonld = False
            self.jsonld_blocks.append("".join(self._current_jsonld).strip())

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
        if self.in_h1:
            self._current_h1.append(data)
        if self.in_jsonld:
            self._current_jsonld.append(data)
        if self._in_style and self.style_blocks:
            self.style_blocks[-1] += data


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        return None


def fetch_url(
    url: str,
    timeout_s: float = 10.0,
    max_redirects: int = 5,
    method: str = "GET",
) -> tuple[int | None, str, float, str | None, str]:
    """Fetch a URL, following redirects explicitly and detecting loops.

    Returns ``(status_code, body_text, elapsed_ms, error, final_url)``.
    """
    opener = urllib.request.build_opener(_NoRedirectHandler())
    current = url
    visited: set[str] = set()
    start = time.perf_counter()

    for _ in range(max_redirects + 1):
        if current in visited:
            elapsed = (time.perf_counter() - start) * 1000.0
            return None, "", elapsed, f"Redirect loop detected at {current}", current
        visited.add(current)

        req = urllib.request.Request(
            current,
            method=method,
            headers={"User-Agent": USER_AGENT},
        )
        try:
            with opener.open(req, timeout=timeout_s) as resp:
                status = int(resp.status)
                raw = resp.read() if method == "GET" else b""
                elapsed = (time.perf_counter() - start) * 1000.0
                return status, raw.decode("utf-8", errors="replace"), elapsed, None, current
        except urllib.error.HTTPError as exc:
            status = int(exc.code)
            if status in {301, 302, 303, 307, 308}:
                loc = exc.headers.get("Location")
                if loc:
                    current = urllib.parse.urljoin(current, loc)
                    continue
            elapsed = (time.perf_counter() - start) * 1000.0
            return status, "", elapsed, f"HTTP {status}", current
        except Exception as exc:  # network errors, timeouts, bad URLs
            elapsed = (time.perf_counter() - start) * 1000.0
            return None, "", elapsed, f"{type(exc).__name__}: {exc}", current

    elapsed = (time.perf_counter() - start) * 1000.0
    return None, "", elapsed, f"Exceeded max redirects ({max_redirects})", current


def find_overflow_hazards(parser: PageHTMLParser) -> list[str]:
    """Find fixed pixel widths >= 480px that can overflow a phone viewport."""
    hazards: list[str] = []
    pattern = re.compile(r"(?<![a-z-])width\s*:\s*(\d+)px", flags=re.IGNORECASE)
    for style in parser.inline_styles:
        for match in pattern.finditer(style):
            if int(match.group(1)) >= 480 and "max-width" not in style.lower():
                hazards.append(style.strip())
                break
    for block in parser.style_blocks:
        for rule in re.finditer(r"([^{}]*)\{([^{}]*)\}", block):
            selector, body = rule.group(1).strip(), rule.group(2)
            if "@media" in selector.lower():
                continue
            for match in pattern.finditer(body):
                if int(match.group(1)) >= 480 and "max-width" not in body.lower():
                    hazards.append(f"{selector} {{{body.strip()}}}")
                    break
    return hazards


def evaluate_baseline_regressions(
    current_checks: list[CheckResult],
    current_metrics: dict[str, Any],
    baseline_data: dict[str, Any],
) -> list[str]:
    """Compare current checks/metrics with a previous JSON report."""
    regressions: list[str] = []
    raw_checks = baseline_data.get("checks", [])
    prev_checks: dict[str, bool] = {}
    if isinstance(raw_checks, list):
        for c in raw_checks:
            if isinstance(c, dict) and "name" in c:
                prev_checks[str(c["name"])] = bool(c.get("passed"))
    for check in current_checks:
        if prev_checks.get(check.name) is True and not check.passed:
            regressions.append(f"Check '{check.name}' regressed from PASS to FAIL: {check.summary}")

    prev_metrics = baseline_data.get("metrics", {})
    if isinstance(prev_metrics, dict):
        for key, label in (
            ("broken_links_count", "Broken links"),
            ("missing_alt_count", "Images missing alt text"),
            ("error_markers_count", "Inline error/placeholder markers"),
        ):
            prev = int(prev_metrics.get(key, 0) or 0)
            curr = int(current_metrics.get(key, 0) or 0)
            if curr > prev:
                regressions.append(f"{label} increased from {prev} to {curr}")
    return regressions


def _error_report(
    url: str,
    checked_at: str,
    status_code: int | None,
    ttfb_ms: float,
    html_bytes: int,
    reasons: list[str],
    warmup: bool,
) -> QAReport:
    return QAReport(
        url=url,
        checked_at_utc=checked_at,
        status="error",
        exit_code=EXIT_ERROR,
        http_status=status_code,
        ttfb_ms=round(ttfb_ms, 2),
        html_bytes=html_bytes,
        metrics={"broken_links_count": 0, "missing_alt_count": 0, "schema_valid": False},
        checks=[
            CheckResult(
                name="reachability",
                passed=False,
                severity="error",
                summary="; ".join(reasons),
            )
        ],
        regressions=[],
        errors=reasons,
        warmup=warmup,
    )


def _check_links(
    parser: PageHTMLParser,
    final_url: str,
    status_code: int | None,
    *,
    check_external_links: bool,
    max_links: int,
    timeout_s: float,
) -> tuple[CheckResult, list[dict[str, Any]]]:
    base_host = urllib.parse.urlparse(final_url).netloc
    broken: list[dict[str, Any]] = []
    seen: set[str] = set()
    candidates: list[str] = []
    for raw_href in parser.links:
        if raw_href.lower().startswith(_SKIP_PREFIXES):
            continue
        abs_url = urllib.parse.urljoin(final_url, raw_href)
        abs_url = urllib.parse.urldefrag(abs_url).url
        parsed = urllib.parse.urlparse(abs_url)
        if parsed.scheme not in {"http", "https"}:
            continue
        if parsed.netloc != base_host and not check_external_links:
            continue
        if abs_url not in seen:
            seen.add(abs_url)
            candidates.append(abs_url)

    checked = candidates[:max_links]
    for link_url in checked:
        l_status, _, _, l_err, _ = fetch_url(link_url, timeout_s=timeout_s)
        if l_err is not None or l_status is None or l_status >= 400:
            broken.append({"url": link_url, "status": l_status, "error": l_err})

    landing_ok = status_code == 200
    result = CheckResult(
        name="http_and_links",
        passed=landing_ok and not broken,
        severity="error",
        summary=(
            f"Landing HTTP {status_code}; checked {len(checked)} "
            f"{'internal+external' if check_external_links else 'internal'} link(s), "
            f"{len(broken)} broken"
        ),
        details={
            "broken_links": broken,
            "checked_count": len(checked),
            "candidate_count": len(candidates),
            "external_checked": check_external_links,
        },
    )
    return result, broken


def run_qa(
    url: str,
    *,
    baseline_path: Path | None = None,
    require_local_business: bool = False,
    check_external_links: bool = False,
    max_links: int = 40,
    max_ttfb_ms: float = 1500.0,
    max_html_kb: float = 512.0,
    timeout_s: float = 10.0,
    warmup: bool = False,
    enable_playwright: bool = False,
    screenshot_dir: Path | None = None,
    browser_executable: str | None = None,
    check_security_headers: bool = False,
    check_robots_ai: bool = False,
    check_schema_structure: bool = False,
    strict_extra_checks: bool = False,
) -> QAReport:
    """Run all checks against ``url`` and return a report.

    Exit codes: 0 pass, 1 fail (including baseline regressions), 2 runtime error
    (unreachable target, server error, or unreadable baseline).
    """
    checked_at = datetime.now(timezone.utc).isoformat()

    if warmup:
        fetch_url(url, timeout_s=timeout_s)

    status_code, html, ttfb_ms, fetch_err, final_url = fetch_url(url, timeout_s=timeout_s)
    html_bytes = len(html.encode("utf-8"))

    if status_code is None or status_code >= 500:
        reason = f"Target URL unreachable or server error (status={status_code}, error={fetch_err})"
        return _error_report(url, checked_at, status_code, ttfb_ms, html_bytes, [reason], warmup)

    baseline_data: dict[str, Any] | None = None
    if baseline_path is not None:
        try:
            loaded: Any = json.loads(baseline_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            reason = f"Baseline unreadable: {baseline_path} ({type(exc).__name__}: {exc})"
            return _error_report(
                url, checked_at, status_code, ttfb_ms, html_bytes, [reason], warmup
            )
        if not isinstance(loaded, dict):
            reason = f"Baseline is not a JSON object: {baseline_path}"
            return _error_report(
                url, checked_at, status_code, ttfb_ms, html_bytes, [reason], warmup
            )
        baseline_data = loaded

    parser = PageHTMLParser()
    parser.feed(html)
    parsed_base = urllib.parse.urlparse(final_url)
    checks: list[CheckResult] = []

    # 1. HTTP status & broken links
    link_check, broken_links = _check_links(
        parser,
        final_url,
        status_code,
        check_external_links=check_external_links,
        max_links=max_links,
        timeout_s=timeout_s,
    )
    checks.append(link_check)

    # 2. Mobile viewport & fixed-width overflow hazards
    viewport = parser.meta_by_name.get("viewport", "")
    viewport_ok = "width=device-width" in viewport.lower().replace(" ", "")
    hazards = find_overflow_hazards(parser)
    checks.append(
        CheckResult(
            name="mobile_viewport",
            passed=viewport_ok and not hazards,
            severity="error",
            summary=(
                f"viewport={'OK' if viewport_ok else 'MISSING/INVALID'}; "
                f"fixed-width overflow hazards={len(hazards)}"
            ),
            details={"viewport": viewport, "overflow_hazards": hazards},
        )
    )

    # 3. Meta tags, Open Graph & JSON-LD schema
    title = "".join(parser.title_parts).strip()
    description = parser.meta_by_name.get("description", "").strip()
    h1_count = len([h for h in parser.h1_list if h])
    og_title = parser.meta_by_prop.get("og:title", "")
    og_desc = parser.meta_by_prop.get("og:description", "")
    og_image = parser.meta_by_prop.get("og:image", "")
    meta_issues: list[str] = []
    meta_warnings: list[str] = []
    if not title:
        meta_issues.append("Missing <title>")
    if not description:
        meta_issues.append("Missing <meta name='description'>")
    if h1_count != 1:
        meta_issues.append(f"Expected 1 non-empty <h1>, found {h1_count}")
    if not parser.canonicals:
        meta_issues.append("Missing <link rel='canonical'>")
    if not og_title:
        meta_warnings.append("Missing og:title")
    if not og_desc:
        meta_warnings.append("Missing og:description")
    if not og_image:
        meta_warnings.append("Missing og:image")

    schema_valid, schema_errors, detected_types = validate_jsonld_blocks(
        parser.jsonld_blocks,
        require_local_business=require_local_business,
    )
    meta_issues.extend(schema_errors)
    if not parser.jsonld_blocks and not require_local_business:
        meta_warnings.append("No JSON-LD structured data found")

    summary = (
        "Meta & JSON-LD valid"
        if not meta_issues
        else f"{len(meta_issues)} issue(s): {'; '.join(meta_issues[:3])}"
    )
    if meta_warnings:
        summary += f" ({len(meta_warnings)} warning(s): {'; '.join(meta_warnings)})"
    checks.append(
        CheckResult(
            name="meta_and_schema",
            passed=not meta_issues,
            severity="error",
            summary=summary,
            details={
                "title": title,
                "description_len": len(description),
                "h1_count": h1_count,
                "canonical_count": len(parser.canonicals),
                "og_present": bool(og_title and og_desc),
                "jsonld_types": detected_types,
                "issues": meta_issues,
                "warnings": meta_warnings,
            },
        )
    )

    # 4. Speed & HTML hygiene
    missing_alt = [
        img.get("src") or "<no-src>" for img in parser.images if not (img.get("alt") or "").strip()
    ]
    mixed_content: list[str] = []
    if parsed_base.scheme == "https":
        assets = [img.get("src") or "" for img in parser.images] + parser.scripts
        mixed_content = [src for src in assets if src.lower().startswith("http://")]
    found_markers = [m for m in ERROR_MARKERS if m in html]
    html_kb = html_bytes / 1024.0
    hygiene_issues: list[str] = []
    if ttfb_ms > max_ttfb_ms:
        hygiene_issues.append(f"TTFB {ttfb_ms:.1f}ms > {max_ttfb_ms:.1f}ms")
    if html_kb > max_html_kb:
        hygiene_issues.append(f"HTML size {html_kb:.1f}KB > {max_html_kb:.1f}KB")
    if missing_alt:
        hygiene_issues.append(f"{len(missing_alt)} image(s) missing alt text")
    if mixed_content:
        hygiene_issues.append(f"{len(mixed_content)} mixed-content http:// asset(s)")
    if found_markers:
        hygiene_issues.append(f"Inline error/placeholder markers: {', '.join(found_markers)}")

    checks.append(
        CheckResult(
            name="speed_and_hygiene",
            passed=not hygiene_issues,
            severity="error",
            summary=(
                f"TTFB {ttfb_ms:.1f}ms{' (after warmup)' if warmup else ''}, "
                f"HTML {html_kb:.1f}KB, 0 asset/error issues"
                if not hygiene_issues
                else "; ".join(hygiene_issues)
            ),
            details={
                "ttfb_ms": round(ttfb_ms, 2),
                "max_ttfb_ms": max_ttfb_ms,
                "warmup": warmup,
                "html_kb": round(html_kb, 2),
                "missing_alt": missing_alt,
                "mixed_content": mixed_content,
                "error_markers": found_markers,
            },
        )
    )

    # 4b. Optional security headers, AI robots rules and JSON-LD structure.
    # Off by default so existing check sets and exit codes stay unchanged.
    if check_security_headers:
        headers, header_err = fetch_response_headers(final_url, timeout_s=timeout_s)
        if header_err:
            checks.append(
                CheckResult(
                    name="security_headers",
                    passed=not strict_extra_checks,
                    severity="error" if strict_extra_checks else "warning",
                    summary=f"Could not read response headers: {header_err}",
                    details={"warnings": [header_err], "strict": strict_extra_checks},
                )
            )
        else:
            checks.append(
                audit_security_headers(
                    headers,
                    scheme=parsed_base.scheme,
                    strict=strict_extra_checks,
                )
            )

    if check_robots_ai:
        robots_text, robots_status, robots_err = fetch_robots_txt(final_url, timeout_s=timeout_s)
        robots_result = audit_robots_ai(
            robots_text,
            robots_status=robots_status,
            strict=strict_extra_checks,
        )
        if robots_err:
            robots_result.details["fetch_error"] = robots_err
            robots_result.summary = (
                f"robots.txt fetch issue: {robots_err}; " + robots_result.summary
            )
        checks.append(robots_result)

    if check_schema_structure:
        checks.append(audit_schema_structure(parser.jsonld_blocks, strict=strict_extra_checks))

    # 5. Optional Playwright visual / console checks
    if enable_playwright:
        checks.append(
            run_playwright_visual_check(
                final_url,
                screenshot_dir=screenshot_dir or Path("screenshots"),
                timeout_s=max(timeout_s, 20.0),
                browser_executable=browser_executable,
            )
        )

    metrics: dict[str, Any] = {
        "broken_links_count": len(broken_links),
        "missing_alt_count": len(missing_alt),
        "mixed_content_count": len(mixed_content),
        "error_markers_count": len(found_markers),
        "schema_valid": schema_valid,
        "ttfb_ms": round(ttfb_ms, 2),
        "html_bytes": html_bytes,
    }

    # 6. Zero-regression baseline gate
    regressions: list[str] = []
    if baseline_data is not None:
        regressions = evaluate_baseline_regressions(checks, metrics, baseline_data)
        checks.append(
            CheckResult(
                name="zero_regression_gate",
                passed=not regressions,
                severity="error",
                summary=(
                    "0 regressions against baseline"
                    if not regressions
                    else f"{len(regressions)} regression(s): {'; '.join(regressions[:2])}"
                ),
                details={"regressions": regressions, "baseline": str(baseline_path)},
            )
        )

    if regressions:
        status, exit_code = "regression_blocked", EXIT_FAIL
    elif all(c.passed for c in checks):
        status, exit_code = "pass", EXIT_PASS
    else:
        status, exit_code = "fail", EXIT_FAIL

    return QAReport(
        url=url,
        checked_at_utc=checked_at,
        status=status,
        exit_code=exit_code,
        http_status=status_code,
        ttfb_ms=round(ttfb_ms, 2),
        html_bytes=html_bytes,
        metrics=metrics,
        checks=checks,
        regressions=regressions,
        errors=[],
        final_url=final_url,
        warmup=warmup,
    )
