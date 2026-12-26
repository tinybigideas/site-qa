"""Command-line interface for site-qa.

Exit codes: 0 = pass, 1 = fail (including baseline regressions), 2 = usage or runtime error.
"""

from __future__ import annotations

import argparse
import sys
import urllib.parse
from collections.abc import Sequence
from pathlib import Path

from site_qa import __version__
from site_qa.checker import run_qa
from site_qa.models import EXIT_ERROR
from site_qa.report import render_json, render_markdown, write_text


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="site-qa",
        description=(
            "Check a web page for HTTP/link errors, mobile viewport problems, meta tags, "
            "JSON-LD schema, speed and HTML hygiene. Exit codes: 0 pass, 1 fail, "
            "2 usage/runtime error."
        ),
    )
    parser.add_argument("--url", required=True, help="Page URL to check (http or https)")
    parser.add_argument(
        "--baseline",
        type=Path,
        default=None,
        help="Previous JSON report for a zero-regression gate",
    )
    parser.add_argument(
        "--require-local-business",
        action="store_true",
        help="Require a LocalBusiness (or subtype) JSON-LD node",
    )
    parser.add_argument(
        "--check-external", action="store_true", help="Also check external http/https links"
    )
    parser.add_argument("--max-links", type=int, default=40, help="Maximum links to check")
    parser.add_argument(
        "--max-ttfb-ms", type=float, default=1500.0, help="TTFB budget in milliseconds"
    )
    parser.add_argument("--max-html-kb", type=float, default=512.0, help="HTML size budget in KB")
    parser.add_argument(
        "--timeout", type=float, default=10.0, help="Per-request timeout in seconds"
    )
    parser.add_argument(
        "--warmup",
        action="store_true",
        help="Fetch the page once before measuring TTFB (cold-cache tolerance)",
    )
    parser.add_argument("--json-out", type=Path, default=None, help="Write the JSON report here")
    parser.add_argument("--md-out", type=Path, default=None, help="Write the Markdown report here")
    parser.add_argument(
        "--playwright",
        action="store_true",
        help="Also run headless desktop (1440x900) and mobile (390x844) browser checks",
    )
    parser.add_argument(
        "--screenshot-dir", type=Path, default=None, help="Folder for Playwright screenshots"
    )
    parser.add_argument(
        "--browser-executable",
        type=str,
        default=None,
        help="Path to a system Chrome/Chromium binary for Playwright",
    )
    parser.add_argument(
        "--check-security-headers",
        action="store_true",
        help="Warn about missing security headers (does not fail unless --strict-extra-checks)",
    )
    parser.add_argument(
        "--check-robots-ai",
        action="store_true",
        help="Report whether AI-search crawlers are allowed, blocked or unspecified in robots.txt",
    )
    parser.add_argument(
        "--check-schema-structure",
        action="store_true",
        help="Warn about FAQPage Q&A gaps and empty Service/LocalBusiness JSON-LD fields",
    )
    parser.add_argument(
        "--extra-checks",
        action="store_true",
        help="Enable security-header, AI robots and JSON-LD structure checks",
    )
    parser.add_argument(
        "--strict-extra-checks",
        action="store_true",
        help="Treat warnings from the optional extra checks as failures",
    )
    parser.add_argument("--quiet", action="store_true", help="Do not print the Markdown report")
    parser.add_argument("--version", action="version", version=f"site-qa {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    scheme = urllib.parse.urlparse(args.url).scheme.lower()
    if scheme not in {"http", "https"}:
        parser.error("--url must start with http:// or https://")
    if args.max_links < 0 or args.timeout <= 0 or args.max_ttfb_ms <= 0 or args.max_html_kb <= 0:
        parser.error("numeric limits must be positive (--max-links may be 0)")

    shot_dir: Path = args.screenshot_dir or (
        args.json_out.parent / "screenshots" if args.json_out else Path("screenshots")
    )

    try:
        report = run_qa(
            args.url,
            baseline_path=args.baseline,
            require_local_business=args.require_local_business,
            check_external_links=args.check_external,
            max_links=args.max_links,
            max_ttfb_ms=args.max_ttfb_ms,
            max_html_kb=args.max_html_kb,
            timeout_s=args.timeout,
            warmup=args.warmup,
            enable_playwright=args.playwright,
            screenshot_dir=shot_dir,
            browser_executable=args.browser_executable,
            check_security_headers=args.check_security_headers or args.extra_checks,
            check_robots_ai=args.check_robots_ai or args.extra_checks,
            check_schema_structure=args.check_schema_structure or args.extra_checks,
            strict_extra_checks=args.strict_extra_checks,
        )
        md = render_markdown(report)
        if args.json_out is not None:
            write_text(args.json_out, render_json(report))
        if args.md_out is not None:
            write_text(args.md_out, md)
    except OSError as exc:
        print(f"site-qa: runtime error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    if not args.quiet:
        print(md, end="")
    return report.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
