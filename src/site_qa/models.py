"""Typed result models shared across site-qa modules."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_ERROR = 2


@dataclass
class CheckResult:
    """Outcome of a single QA check."""

    name: str
    passed: bool
    severity: str  # "error" | "warning" | "info"
    summary: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class QAReport:
    """Full result of one site-qa run."""

    url: str
    checked_at_utc: str
    status: str  # "pass" | "fail" | "regression_blocked" | "error"
    exit_code: int
    http_status: int | None
    ttfb_ms: float
    html_bytes: int
    metrics: dict[str, Any]
    checks: list[CheckResult]
    regressions: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    final_url: str | None = None
    warmup: bool = False
