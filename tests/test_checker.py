from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import pytest

from site_qa.checker import (
    PageHTMLParser,
    evaluate_baseline_regressions,
    fetch_url,
    find_overflow_hazards,
    run_qa,
)
from site_qa.models import EXIT_ERROR, EXIT_FAIL, EXIT_PASS, CheckResult


def _by_name(report_checks: list[CheckResult]) -> dict[str, CheckResult]:
    return {c.name: c for c in report_checks}


def test_clean_page_passes(local_server: str) -> None:
    report = run_qa(f"{local_server}/clean", require_local_business=True)
    assert report.exit_code == EXIT_PASS
    assert report.status == "pass"
    assert all(c.passed for c in report.checks)
    assert {c.name for c in report.checks} == {
        "http_and_links",
        "mobile_viewport",
        "meta_and_schema",
        "speed_and_hygiene",
    }


def test_redirect_is_followed(local_server: str) -> None:
    report = run_qa(f"{local_server}/redirect")
    assert report.exit_code == EXIT_PASS
    assert report.final_url == f"{local_server}/clean"


def test_broken_page_catches_failures(local_server: str) -> None:
    report = run_qa(f"{local_server}/broken", require_local_business=True)
    assert report.exit_code == EXIT_FAIL
    assert report.status == "fail"
    by_name = _by_name(report.checks)
    assert not by_name["http_and_links"].passed
    assert not by_name["mobile_viewport"].passed
    assert not by_name["meta_and_schema"].passed
    assert not by_name["speed_and_hygiene"].passed
    assert report.metrics["broken_links_count"] == 2
    assert report.metrics["missing_alt_count"] == 1
    assert report.metrics["error_markers_count"] == 1


def test_landing_404_fails(local_server: str) -> None:
    report = run_qa(f"{local_server}/not-found-page")
    assert report.http_status == 404
    assert report.exit_code == EXIT_FAIL
    assert not _by_name(report.checks)["http_and_links"].passed


def test_unreachable_and_5xx_are_runtime_errors(local_server: str) -> None:
    err500 = run_qa(f"{local_server}/server-err")
    assert err500.exit_code == EXIT_ERROR
    assert err500.status == "error"

    down = run_qa("http://127.0.0.1:9/", timeout_s=2.0)
    assert down.exit_code == EXIT_ERROR
    assert down.errors


def test_redirect_loop_detected(local_server: str) -> None:
    status, _, _, err, _ = fetch_url(f"{local_server}/loop-a")
    assert status is None
    assert err is not None and "Redirect loop" in err


def test_professional_service_page_without_telephone_passes(local_server: str) -> None:
    report = run_qa(f"{local_server}/professional", require_local_business=True)
    assert report.exit_code == EXIT_PASS, [c.summary for c in report.checks]
    assert (
        "ProfessionalService" in _by_name(report.checks)["meta_and_schema"].details["jsonld_types"]
    )


def test_ttfb_budget_and_warmup(local_server: str) -> None:
    slow = run_qa(f"{local_server}/clean", max_ttfb_ms=0.0001)
    assert slow.exit_code == EXIT_FAIL
    assert "TTFB" in _by_name(slow.checks)["speed_and_hygiene"].summary

    warm = run_qa(f"{local_server}/clean", warmup=True)
    assert warm.warmup is True
    assert warm.exit_code == EXIT_PASS
    assert _by_name(warm.checks)["speed_and_hygiene"].details["warmup"] is True


def test_html_size_budget(local_server: str) -> None:
    report = run_qa(f"{local_server}/clean", max_html_kb=0.1)
    assert report.exit_code == EXIT_FAIL
    assert "HTML size" in _by_name(report.checks)["speed_and_hygiene"].summary


def test_external_links_optional(local_server: str) -> None:
    # External links are skipped unless requested; the fixture page has none,
    # so both modes should agree here.
    a = run_qa(f"{local_server}/clean")
    b = run_qa(f"{local_server}/clean", check_external_links=True)
    assert a.exit_code == b.exit_code == EXIT_PASS
    assert _by_name(b.checks)["http_and_links"].details["external_checked"] is True


def test_baseline_regression_blocks(local_server: str, tmp_path: Path) -> None:
    baseline = run_qa(f"{local_server}/clean", require_local_business=True)
    baseline_file = tmp_path / "baseline.json"
    baseline_file.write_text(json.dumps(asdict(baseline)), encoding="utf-8")

    after = run_qa(
        f"{local_server}/regressed", baseline_path=baseline_file, require_local_business=True
    )
    assert after.exit_code == EXIT_FAIL
    assert after.status == "regression_blocked"
    assert any("Broken links increased" in r for r in after.regressions)
    assert _by_name(after.checks)["zero_regression_gate"].passed is False


def test_baseline_same_page_no_regression(local_server: str, tmp_path: Path) -> None:
    baseline = run_qa(f"{local_server}/clean")
    baseline_file = tmp_path / "baseline.json"
    baseline_file.write_text(json.dumps(asdict(baseline)), encoding="utf-8")
    again = run_qa(f"{local_server}/clean", baseline_path=baseline_file)
    assert again.exit_code == EXIT_PASS
    assert again.regressions == []


def test_unreadable_baseline_is_runtime_error(local_server: str, tmp_path: Path) -> None:
    missing = run_qa(f"{local_server}/clean", baseline_path=tmp_path / "nope.json")
    assert missing.exit_code == EXIT_ERROR
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert run_qa(f"{local_server}/clean", baseline_path=bad).exit_code == EXIT_ERROR
    arr = tmp_path / "arr.json"
    arr.write_text("[]", encoding="utf-8")
    assert run_qa(f"{local_server}/clean", baseline_path=arr).exit_code == EXIT_ERROR


def test_evaluate_baseline_detects_pass_to_fail() -> None:
    checks = [CheckResult(name="mobile_viewport", passed=False, severity="error", summary="x")]
    baseline = {"checks": [{"name": "mobile_viewport", "passed": True}], "metrics": {}}
    regs = evaluate_baseline_regressions(checks, {}, baseline)
    assert len(regs) == 1 and "mobile_viewport" in regs[0]


def test_parser_collects_page_facts() -> None:
    parser = PageHTMLParser()
    parser.feed(
        "<html><head><title>T</title><meta name='viewport' content='width=device-width'>"
        "<link rel='canonical' href='/c'><style>.wide { width: 1200px; }</style></head>"
        "<body><h1>H</h1><a href='/a'>a</a></body></html>"
    )
    assert "".join(parser.title_parts) == "T"
    assert parser.h1_list == ["H"]
    assert parser.canonicals == ["/c"]
    assert parser.links == ["/a"]
    hazards = find_overflow_hazards(parser)
    assert len(hazards) == 1


def test_max_width_is_not_a_hazard() -> None:
    parser = PageHTMLParser()
    parser.feed('<div style="max-width: 1200px; width: 100%"></div>')
    assert find_overflow_hazards(parser) == []


@pytest.mark.parametrize("style", ['<div style="width: 300px"></div>'])
def test_small_fixed_width_is_not_a_hazard(style: str) -> None:
    parser = PageHTMLParser()
    parser.feed(style)
    assert find_overflow_hazards(parser) == []
