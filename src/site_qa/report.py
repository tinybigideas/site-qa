"""Serialise QA reports as JSON and Markdown."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from site_qa.models import QAReport


def report_to_dict(report: QAReport) -> dict[str, object]:
    return asdict(report)


def render_json(report: QAReport) -> str:
    return json.dumps(asdict(report), indent=2, ensure_ascii=False) + "\n"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render_markdown(report: QAReport) -> str:
    lines = [
        f"# site-qa report: {report.status.upper()}",
        "",
        f"- **URL:** {report.url}",
        f"- **Checked (UTC):** {report.checked_at_utc}",
        f"- **HTTP status:** {report.http_status} | **TTFB:** {report.ttfb_ms} ms"
        f"{' (after warmup)' if report.warmup else ''} | **HTML:** {report.html_bytes} bytes",
        f"- **Exit code:** {report.exit_code}",
        "",
        "## Checks",
        "",
        "| Check | Result | Summary |",
        "|---|---|---|",
    ]
    for c in report.checks:
        if c.passed and c.severity == "warning" and c.details.get("warnings"):
            badge = "WARN"
        else:
            badge = "PASS" if c.passed else "FAIL"
        lines.append(f"| `{c.name}` | **{badge}** | {_cell(c.summary)} |")

    if report.regressions:
        lines.extend(["", "## Regressions against baseline", ""])
        lines.extend(f"- {r}" for r in report.regressions)

    if report.errors:
        lines.extend(["", "## Runtime errors", ""])
        lines.extend(f"- {e}" for e in report.errors)

    broken: list[object] = []
    for c in report.checks:
        items = c.details.get("broken_links")
        if isinstance(items, list):
            broken.extend(items)
    if broken:
        lines.extend(["", "## Broken links", ""])
        for item in broken:
            if isinstance(item, dict):
                lines.append(f"- {item.get('url')} (status {item.get('status')})")

    return "\n".join(lines) + "\n"


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
