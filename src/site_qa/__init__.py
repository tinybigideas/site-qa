"""site-qa: stdlib-first website QA checks for SEO, mobile, links and speed."""

__version__ = "0.2.0"

from site_qa.checker import run_qa  # noqa: E402
from site_qa.models import EXIT_ERROR, EXIT_FAIL, EXIT_PASS, CheckResult, QAReport

__all__ = [
    "EXIT_ERROR",
    "EXIT_FAIL",
    "EXIT_PASS",
    "CheckResult",
    "QAReport",
    "__version__",
    "run_qa",
]
