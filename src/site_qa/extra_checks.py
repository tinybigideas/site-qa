"""Optional deterministic checks: security headers, AI robots rules, JSON-LD structure.

These checks are opt-in so existing site-qa runs keep the same check set.
Findings are warnings: they are reported, but they do not fail the run unless
the caller asks for strict mode.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from typing import Any

from site_qa.models import CheckResult

AI_CRAWLERS: tuple[str, ...] = ("OAI-SearchBot", "ClaudeBot", "PerplexityBot", "GPTBot")

_LOCAL_TYPES = frozenset({"ProfessionalService", "LocalBusiness"})


def _header_map(headers: Mapping[str, str]) -> dict[str, str]:
    return {str(k).lower(): str(v) for k, v in headers.items()}


def audit_security_headers(
    headers: Mapping[str, str],
    *,
    scheme: str,
    strict: bool = False,
) -> CheckResult:
    """Warn when common browser security headers are missing or weak."""
    lowered = _header_map(headers)
    warnings: list[str] = []
    present: dict[str, str | None] = {}

    hsts = lowered.get("strict-transport-security")
    present["strict-transport-security"] = hsts
    if scheme == "https":
        if not hsts:
            warnings.append("Missing Strict-Transport-Security")
    else:
        present["strict-transport-security_note"] = "HSTS is only expected on HTTPS"

    xcto = lowered.get("x-content-type-options")
    present["x-content-type-options"] = xcto
    if not xcto or xcto.strip().lower() != "nosniff":
        warnings.append("Missing or weak X-Content-Type-Options: nosniff")

    referrer = lowered.get("referrer-policy")
    present["referrer-policy"] = referrer
    if not referrer:
        warnings.append("Missing Referrer-Policy")

    xfo = lowered.get("x-frame-options")
    csp = lowered.get("content-security-policy")
    present["x-frame-options"] = xfo
    present["content-security-policy"] = csp
    frame_ancestors = bool(csp and "frame-ancestors" in csp.lower())
    if not xfo and not frame_ancestors:
        warnings.append(
            "Missing clickjacking protection (X-Frame-Options or CSP frame-ancestors)"
        )

    failed = bool(warnings) and strict
    if warnings:
        summary = f"{len(warnings)} security-header warning(s): {'; '.join(warnings)}"
    else:
        summary = "Security headers present"
    return CheckResult(
        name="security_headers",
        passed=not failed,
        severity="error" if strict else "warning",
        summary=summary,
        details={"warnings": warnings, "headers": present, "strict": strict, "scheme": scheme},
    )


def parse_robots_groups(text: str) -> list[dict[str, Any]]:
    """Parse robots.txt into groups of user-agents and allow/disallow rules."""
    groups: list[dict[str, Any]] = []
    agents: list[str] = []
    rules: list[tuple[str, str]] = []
    seen_rule = False

    def flush() -> None:
        nonlocal agents, rules, seen_rule
        if agents:
            groups.append({"agents": agents, "rules": rules})
        agents = []
        rules = []
        seen_rule = False

    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        field, value = line.split(":", 1)
        field_l = field.strip().lower()
        value = value.strip()
        if field_l == "user-agent":
            if seen_rule:
                flush()
            agents.append(value)
        elif field_l in {"allow", "disallow"}:
            if not agents:
                continue
            seen_rule = True
            rules.append((field_l, value))
    flush()
    return groups


def _rules_for_agent(groups: list[dict[str, Any]], agent: str) -> list[tuple[str, str]] | None:
    specific: list[tuple[str, str]] = []
    star: list[tuple[str, str]] = []
    found_specific = False
    found_star = False
    agent_l = agent.lower()
    for group in groups:
        names = [str(a).lower() for a in group["agents"]]
        rules = list(group["rules"])
        if agent_l in names:
            found_specific = True
            specific.extend(rules)
        elif "*" in names:
            found_star = True
            star.extend(rules)
    if found_specific:
        return specific
    if found_star:
        return star
    return None


def crawler_access(rules: list[tuple[str, str]] | None) -> str:
    """Return allowed, blocked or unspecified for the site root."""
    if rules is None:
        return "unspecified"
    blocked = False
    allowed_root = False
    for field, value in rules:
        path = value.strip()
        if field == "disallow" and path in {"/", "/*"}:
            blocked = True
        if field == "allow" and path in {"/", "/*", ""}:
            allowed_root = True
        if field == "disallow" and path == "":
            allowed_root = True
    if blocked and not allowed_root:
        return "blocked"
    return "allowed"


def audit_robots_ai(
    robots_text: str | None,
    *,
    robots_status: int | None,
    strict: bool = False,
) -> CheckResult:
    """Report whether named AI-search crawlers are allowed, blocked or unspecified."""
    statuses: dict[str, str] = {}
    if robots_text is None or robots_status == 404:
        for bot in AI_CRAWLERS:
            statuses[bot] = "unspecified"
        groups: list[dict[str, Any]] = []
    else:
        groups = parse_robots_groups(robots_text)
        for bot in AI_CRAWLERS:
            statuses[bot] = crawler_access(_rules_for_agent(groups, bot))

    blocked = [bot for bot, state in statuses.items() if state == "blocked"]
    warnings = [f"{bot} is blocked" for bot in blocked]
    summary = ", ".join(f"{bot}={state}" for bot, state in statuses.items())
    if robots_status is not None:
        summary = f"robots.txt HTTP {robots_status}; " + summary
    failed = bool(blocked) and strict
    return CheckResult(
        name="robots_ai_crawlers",
        passed=not failed,
        severity="error" if strict else "warning",
        summary=summary,
        details={
            "crawlers": statuses,
            "warnings": warnings,
            "robots_status": robots_status,
            "group_count": len(groups),
            "strict": strict,
        },
    )


def _types_of(node: dict[str, Any]) -> list[str]:
    raw = node.get("@type")
    values = raw if isinstance(raw, list) else [raw]
    out: list[str] = []
    for value in values:
        if not isinstance(value, str):
            continue
        cleaned = value.strip()
        for prefix in ("https://schema.org/", "http://schema.org/", "schema:"):
            if cleaned.startswith(prefix):
                cleaned = cleaned[len(prefix) :]
        if cleaned:
            out.append(cleaned)
    return out


def _is_empty(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict)):
        return len(value) == 0
    return False


def _walk_nodes(parsed: Any) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []
    if isinstance(parsed, dict) and isinstance(parsed.get("@graph"), list):
        candidates: list[Any] = list(parsed["@graph"])
    elif isinstance(parsed, list):
        candidates = list(parsed)
    else:
        candidates = [parsed]
    for item in candidates:
        if isinstance(item, dict):
            nodes.append(item)
    return nodes


def _faq_warnings(node: dict[str, Any], label: str) -> list[str]:
    warnings: list[str] = []
    entities = node.get("mainEntity")
    if _is_empty(entities):
        warnings.append(f"{label} FAQPage missing mainEntity Q&A pairs")
        return warnings
    items = entities if isinstance(entities, list) else [entities]
    for i, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            warnings.append(f"{label} FAQPage mainEntity #{i} is not an object")
            continue
        types = _types_of(item)
        if types and "Question" not in types:
            warnings.append(f"{label} FAQPage mainEntity #{i} is not a Question")
        if _is_empty(item.get("name")):
            warnings.append(f"{label} FAQPage question #{i} missing name")
        answer = item.get("acceptedAnswer")
        if _is_empty(answer):
            warnings.append(f"{label} FAQPage question #{i} missing acceptedAnswer")
            continue
        answers = answer if isinstance(answer, list) else [answer]
        for ans in answers:
            if not isinstance(ans, dict):
                warnings.append(f"{label} FAQPage question #{i} acceptedAnswer is not an object")
                continue
            ans_types = _types_of(ans)
            if ans_types and "Answer" not in ans_types:
                warnings.append(f"{label} FAQPage question #{i} acceptedAnswer is not an Answer")
            if _is_empty(ans.get("text")):
                warnings.append(f"{label} FAQPage question #{i} acceptedAnswer missing text")
    return warnings


def _empty_field_warnings(node: dict[str, Any], label: str, types: list[str]) -> list[str]:
    warnings: list[str] = []
    watched = [t for t in types if t in _LOCAL_TYPES or t == "Service"]
    if not watched:
        return warnings
    kind = watched[0]
    for key, value in node.items():
        if key.startswith("@"):
            continue
        if _is_empty(value):
            warnings.append(f"{label} {kind} has empty field '{key}'")
    if kind == "Service" and _is_empty(node.get("name")) and "name" not in node:
        warnings.append(f"{label} Service missing name")
    return warnings


def audit_schema_structure(blocks: list[str], *, strict: bool = False) -> CheckResult:
    """Check FAQPage Q&A structure and empty LocalBusiness/Service fields."""
    warnings: list[str] = []
    invalid: list[str] = []
    seen_types: list[str] = []
    for idx, raw in enumerate(blocks, start=1):
        label = f"JSON-LD block #{idx}"
        try:
            parsed: Any = json.loads(raw)
        except json.JSONDecodeError as exc:
            invalid.append(f"{label} invalid JSON: {exc.msg}")
            continue
        for node in _walk_nodes(parsed):
            types = _types_of(node)
            seen_types.extend(types)
            if "FAQPage" in types:
                warnings.extend(_faq_warnings(node, label))
            warnings.extend(_empty_field_warnings(node, label, types))
    warnings.extend(invalid)
    failed = bool(invalid) or (strict and bool(warnings))
    if warnings:
        summary = f"{len(warnings)} structured-data warning(s): {'; '.join(warnings[:3])}"
    else:
        summary = "FAQPage and Service/LocalBusiness structure looks complete"
    return CheckResult(
        name="schema_structure",
        passed=not failed,
        severity="error" if failed else "warning",
        summary=summary,
        details={
            "warnings": warnings,
            "invalid_json": invalid,
            "jsonld_types": seen_types,
            "strict": strict,
        },
    )


def fetch_response_headers(
    url: str, timeout_s: float = 10.0
) -> tuple[dict[str, str], str | None]:
    """Return response headers for url, following redirects. Read-only GET."""
    req = urllib.request.Request(url, headers={"User-Agent": "site-qa"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return {k: v for k, v in resp.headers.items()}, None
    except urllib.error.HTTPError as exc:
        return {k: v for k, v in exc.headers.items()}, None
    except Exception as exc:  # network errors
        return {}, f"{type(exc).__name__}: {exc}"


def fetch_robots_txt(
    page_url: str, timeout_s: float = 10.0
) -> tuple[str | None, int | None, str | None]:
    """Fetch /robots.txt for the page origin. Returns (text, status, error)."""
    parsed = urllib.parse.urlparse(page_url)
    robots_url = urllib.parse.urlunparse((parsed.scheme, parsed.netloc, "/robots.txt", "", "", ""))
    req = urllib.request.Request(robots_url, headers={"User-Agent": "site-qa"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return body, int(resp.status), None
    except urllib.error.HTTPError as exc:
        if int(exc.code) == 404:
            return None, 404, None
        return None, int(exc.code), f"HTTP {exc.code}"
    except Exception as exc:
        return None, None, f"{type(exc).__name__}: {exc}"
