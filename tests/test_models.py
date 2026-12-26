from __future__ import annotations

from site_qa import EXIT_ERROR, EXIT_FAIL, EXIT_PASS, CheckResult, QAReport, __version__
from site_qa.report import render_json, render_markdown


def test_exit_codes() -> None:
    assert (EXIT_PASS, EXIT_FAIL, EXIT_ERROR) == (0, 1, 2)
    assert __version__ == "0.2.0"


def test_report_rendering_escapes_pipes() -> None:
    report = QAReport(
        url="http://example.com",
        checked_at_utc="2026-01-01T00:00:00+00:00",
        status="error",
        exit_code=2,
        http_status=None,
        ttfb_ms=0.0,
        html_bytes=0,
        metrics={},
        checks=[CheckResult("reachability", False, "error", "a | b")],
        errors=["unreachable"],
    )
    md = render_markdown(report)
    assert "a \\ | b".replace(" ", "") in md.replace(" ", "")
    assert "## Runtime errors" in md
    assert '"exit_code": 2' in render_json(report)
