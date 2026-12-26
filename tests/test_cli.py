from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from site_qa.cli import main
from site_qa.models import EXIT_ERROR, EXIT_FAIL, EXIT_PASS


def test_cli_pass_writes_json_and_markdown(
    local_server: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    json_out = tmp_path / "out" / "report.json"
    md_out = tmp_path / "out" / "report.md"
    code = main(
        ["--url", f"{local_server}/clean", "--json-out", str(json_out), "--md-out", str(md_out)]
    )
    assert code == EXIT_PASS
    data = json.loads(json_out.read_text(encoding="utf-8"))
    assert data["status"] == "pass"
    assert data["exit_code"] == 0
    md = md_out.read_text(encoding="utf-8")
    assert "# site-qa report: PASS" in md
    assert "| `http_and_links` | **PASS** |" in md
    assert "# site-qa report: PASS" in capsys.readouterr().out


def test_cli_fail_exit_1(local_server: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--url", f"{local_server}/broken", "--quiet"]) == EXIT_FAIL
    assert capsys.readouterr().out == ""


def test_cli_runtime_error_exit_2(local_server: str) -> None:
    assert main(["--url", f"{local_server}/server-err", "--quiet"]) == EXIT_ERROR


def test_cli_usage_errors_exit_2() -> None:
    with pytest.raises(SystemExit) as missing:
        main([])
    assert missing.value.code == 2
    with pytest.raises(SystemExit) as bad_scheme:
        main(["--url", "ftp://example.com"])
    assert bad_scheme.value.code == 2
    with pytest.raises(SystemExit) as bad_limit:
        main(["--url", "http://example.com", "--max-ttfb-ms", "0"])
    assert bad_limit.value.code == 2


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "site-qa" in capsys.readouterr().out


def test_module_invocation_end_to_end(local_server: str, tmp_path: Path) -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "site_qa",
            "--url",
            f"{local_server}/clean",
            "--warmup",
            "--json-out",
            str(tmp_path / "r.json"),
            "--md-out",
            str(tmp_path / "r.md"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))["warmup"] is True
    assert (tmp_path / "r.md").exists()


def test_report_lists_broken_links(local_server: str, tmp_path: Path) -> None:
    md_out = tmp_path / "broken.md"
    code = main(["--url", f"{local_server}/broken", "--md-out", str(md_out), "--quiet"])
    assert code == EXIT_FAIL
    md = md_out.read_text(encoding="utf-8")
    assert "## Broken links" in md
    assert "/does-not-exist" in md
