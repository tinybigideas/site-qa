from __future__ import annotations

from site_qa.cli import main
from site_qa.extra_checks import (
    audit_robots_ai,
    audit_schema_structure,
    audit_security_headers,
    crawler_access,
    parse_robots_groups,
)
from site_qa.models import EXIT_FAIL, EXIT_PASS


def test_security_headers_warn_when_missing() -> None:
    result = audit_security_headers({}, scheme="https")
    assert result.passed is True
    assert result.severity == "warning"
    warnings = result.details["warnings"]
    assert "Missing Strict-Transport-Security" in warnings
    assert "Missing or weak X-Content-Type-Options: nosniff" in warnings
    assert "Missing Referrer-Policy" in warnings
    assert any("clickjacking" in w for w in warnings)


def test_security_headers_pass_when_present() -> None:
    result = audit_security_headers(
        {
            "Strict-Transport-Security": "max-age=31536000",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "strict-origin-when-cross-origin",
            "Content-Security-Policy": "frame-ancestors 'none'",
        },
        scheme="https",
    )
    assert result.details["warnings"] == []
    assert result.summary == "Security headers present"


def test_x_frame_options_satisfies_clickjacking_check() -> None:
    result = audit_security_headers(
        {
            "strict-transport-security": "max-age=1",
            "x-content-type-options": "nosniff",
            "referrer-policy": "no-referrer",
            "x-frame-options": "DENY",
        },
        scheme="https",
    )
    assert result.details["warnings"] == []


def test_http_does_not_require_hsts() -> None:
    result = audit_security_headers(
        {
            "x-content-type-options": "nosniff",
            "referrer-policy": "no-referrer",
            "x-frame-options": "SAMEORIGIN",
        },
        scheme="http",
    )
    assert "Missing Strict-Transport-Security" not in result.details["warnings"]


def test_strict_security_headers_fail() -> None:
    result = audit_security_headers({}, scheme="https", strict=True)
    assert result.passed is False
    assert result.severity == "error"


def test_robots_ai_specific_and_star_rules() -> None:
    text = """
User-agent: *
Allow: /

User-agent: GPTBot
Disallow: /

User-agent: ClaudeBot
Allow: /
"""
    result = audit_robots_ai(text, robots_status=200)
    crawlers = result.details["crawlers"]
    assert crawlers["GPTBot"] == "blocked"
    assert crawlers["ClaudeBot"] == "allowed"
    assert crawlers["OAI-SearchBot"] == "allowed"
    assert crawlers["PerplexityBot"] == "allowed"
    assert result.passed is True


def test_robots_missing_is_unspecified() -> None:
    result = audit_robots_ai(None, robots_status=404)
    assert set(result.details["crawlers"].values()) == {"unspecified"}


def test_robots_groups_and_empty_disallow() -> None:
    groups = parse_robots_groups("User-agent: PerplexityBot\nDisallow:\n")
    assert groups[0]["agents"] == ["PerplexityBot"]
    assert crawler_access(groups[0]["rules"]) == "allowed"
    assert crawler_access(None) == "unspecified"
    assert crawler_access([("disallow", "/")]) == "blocked"


def test_faq_and_empty_service_fields() -> None:
    faq = """
    {
      "@context": "https://schema.org",
      "@type": "FAQPage",
      "mainEntity": [
        {"@type": "Question", "name": "Do you open on Saturdays?"}
      ]
    }
    """
    service = """
    {
      "@context": "https://schema.org",
      "@type": "Service",
      "name": "Dental implants",
      "provider": ""
    }
    """
    local = """
    {
      "@context": "https://schema.org",
      "@type": "ProfessionalService",
      "name": "Example",
      "url": "https://example.com/",
      "telephone": ""
    }
    """
    result = audit_schema_structure([faq, service, local])
    warnings = result.details["warnings"]
    assert any("missing acceptedAnswer" in w for w in warnings)
    assert any("empty field 'provider'" in w for w in warnings)
    assert any("empty field 'telephone'" in w for w in warnings)
    assert result.passed is True


def test_valid_faq_pairs_have_no_warnings() -> None:
    faq = """
    {
      "@context": "https://schema.org",
      "@type": "FAQPage",
      "mainEntity": [
        {
          "@type": "Question",
          "name": "Do you open on Saturdays?",
          "acceptedAnswer": {"@type": "Answer", "text": "Yes, by appointment."}
        }
      ]
    }
    """
    result = audit_schema_structure([faq])
    assert result.details["warnings"] == []


def test_invalid_jsonld_fails_structure_check() -> None:
    result = audit_schema_structure(["{ invalid"])
    assert result.passed is False
    assert result.details["invalid_json"]


def test_extra_checks_are_opt_in(local_server: str) -> None:
    code = main(["--url", f"{local_server}/clean", "--quiet"])
    assert code == EXIT_PASS


def test_cli_extra_checks_report_warnings_without_failing(
    local_server: str, tmp_path, capsys
) -> None:
    json_out = tmp_path / "extra.json"
    code = main(
        [
            "--url",
            f"{local_server}/clean",
            "--extra-checks",
            "--json-out",
            str(json_out),
        ]
    )
    assert code == EXIT_PASS
    import json

    data = json.loads(json_out.read_text(encoding="utf-8"))
    names = {c["name"] for c in data["checks"]}
    assert {"security_headers", "robots_ai_crawlers", "schema_structure"} <= names
    out = capsys.readouterr().out
    assert "security_headers" in out
    assert "WARN" in out


def test_cli_strict_extra_checks_can_fail(local_server: str) -> None:
    code = main(
        [
            "--url",
            f"{local_server}/clean",
            "--check-security-headers",
            "--strict-extra-checks",
            "--quiet",
        ]
    )
    assert code == EXIT_FAIL
