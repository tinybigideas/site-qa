# site-qa

A small, stdlib-first command-line checker for web pages. Point it at a staging or production URL and it reports broken links, mobile viewport problems, missing meta tags, JSON-LD structured-data issues, slow responses and leftover placeholder text. An optional Playwright mode adds real-browser screenshots, mobile overflow and console-error checks.

- **Zero required dependencies.** Core checks use only the Python standard library (Python 3.10+).
- **CI friendly.** Clear exit codes and JSON plus Markdown reports; a composite GitHub Action writes the Markdown report to the job summary.
- **Regression gate.** Compare a run with an earlier JSON report and fail if anything got worse.

## Install

site-qa is not on PyPI yet, so install it from this repository:

```bash
pip install "site-qa @ git+https://github.com/tinybigideas/site-qa.git"                 # core checks (stdlib only)
pip install "site-qa[playwright] @ git+https://github.com/tinybigideas/site-qa.git"     # adds optional browser checks
playwright install chromium                                                            # only needed for --playwright
```

From a checkout:

```bash
git clone https://github.com/tinybigideas/site-qa.git
cd site-qa
pip install .
pip install -e ".[dev]"   # for development, with pytest, ruff and mypy
```

## Quickstart

```bash
site-qa --url https://example.com
site-qa --url https://example.com --json-out report.json --md-out report.md
site-qa --url https://example.com --warmup --max-ttfb-ms 2000
site-qa --url https://example.com --baseline previous-report.json
site-qa --url https://example.com --playwright --screenshot-dir screenshots
```

### Exit codes

| Code | Meaning |
|---|---|
| `0` | Pass: every check passed and no baseline regression |
| `1` | Fail: one or more checks failed, or a baseline regression was found |
| `2` | Usage or runtime error: bad arguments, unreachable target, HTTP 5xx, or unreadable baseline |

## CLI flags

| Flag | Default | Description |
|---|---|---|
| `--url URL` | required | Page to check (`http` or `https`) |
| `--baseline PATH` | none | Previous JSON report; fail if a passing check now fails or error counts rise |
| `--require-local-business` | off | Require a `LocalBusiness` (or subtype) JSON-LD node |
| `--check-external` | off | Also check external `http`/`https` links (internal links are always checked) |
| `--max-links N` | `40` | Maximum number of links to check |
| `--max-ttfb-ms MS` | `1500` | Time-to-first-byte budget in milliseconds |
| `--max-html-kb KB` | `512` | HTML size budget in KB |
| `--timeout S` | `10` | Per-request timeout in seconds |
| `--warmup` | off | Fetch the page once before measuring TTFB, to tolerate cold caches |
| `--json-out PATH` | none | Write the JSON report |
| `--md-out PATH` | none | Write the Markdown report |
| `--playwright` | off | Desktop (1440x900) and mobile (390x844) screenshots, mobile horizontal overflow, console and page errors |
| `--screenshot-dir PATH` | `screenshots` | Where Playwright screenshots are saved |
| `--browser-executable PATH` | auto | System Chrome/Chromium binary for Playwright |
| `--quiet` | off | Do not print the Markdown report |
| `--version` | | Print the version |
| `--check-security-headers` | off | Warn if `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, or clickjacking protection is missing |
| `--check-robots-ai` | off | Report whether `OAI-SearchBot`, `ClaudeBot`, `PerplexityBot` and `GPTBot` are allowed, blocked or unspecified in robots.txt |
| `--check-schema-structure` | off | Warn about incomplete FAQPage Q&A pairs and empty `Service`, `ProfessionalService` or `LocalBusiness` fields |
| `--extra-checks` | off | Enable the three optional checks above |
| `--strict-extra-checks` | off | Treat warnings from the optional checks as failures |

## What is checked

| Check | Details |
|---|---|
| `http_and_links` | Landing page returns HTTP 200; internal links (and external links with `--check-external`) do not return 4xx/5xx or redirect loops |
| `mobile_viewport` | `<meta name="viewport">` includes `width=device-width`; inline styles and `<style>` rules with a fixed `width` of 480px or more (without `max-width`) are flagged |
| `meta_and_schema` | `<title>`, meta description, exactly one non-empty `<h1>`, canonical link; JSON-LD parses and has `@context`/`@type`. Open Graph tags and missing JSON-LD are reported as warnings |
| `speed_and_hygiene` | TTFB budget, HTML size budget, images missing `alt`, mixed `http://` assets on HTTPS pages, inline error or placeholder markers |
| `playwright_visual` | Optional: screenshots, mobile horizontal overflow, console errors, uncaught page errors |
| `security_headers` | Optional (`--check-security-headers` or `--extra-checks`): warns on missing security headers. Does not fail the run unless `--strict-extra-checks` |
| `robots_ai_crawlers` | Optional (`--check-robots-ai` or `--extra-checks`): allowed, blocked or unspecified for OAI-SearchBot, ClaudeBot, PerplexityBot and GPTBot |
| `schema_structure` | Optional (`--check-schema-structure` or `--extra-checks`): FAQPage question and answer pairs, empty Service/LocalBusiness fields, invalid JSON-LD |
| `zero_regression_gate` | Optional: comparison with `--baseline` |

### JSON-LD rules

`@graph` containers, top-level arrays and full schema.org type URLs are supported.

| Type | Required fields |
|---|---|
| `ProfessionalService` | `name`, `url`, `address` |
| `LocalBusiness` and other local-business subtypes | `name`, `url`, `telephone`, `address` |
| `Organization` | `name`, `url` |
| `Person` | `name` |
| `WebSite` | `name`, `url` |
| `FAQPage` | `mainEntity`; each question needs `name` and `acceptedAnswer` with `text` |
| `ProfilePage` | `mainEntity` |

## GitHub Action

```yaml
name: Site QA
on:
  workflow_dispatch:
  schedule:
    - cron: "0 6 * * *"

jobs:
  qa:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: tinybigideas/site-qa@v0.2.0
        with:
          url: https://example.com
          playwright: "true"
          warmup: "true"
          max-ttfb-ms: "2000"
```

The action installs `site-qa` from its own checkout, runs it, writes `site-qa-report.json` and `site-qa-report.md`, appends the Markdown report to `$GITHUB_STEP_SUMMARY`, and fails the step with the `site-qa` exit code. Its `exit-code` output holds that code.

## Sample output

```markdown
# site-qa report: PASS

- **URL:** http://127.0.0.1:8000/clean
- **Checked (UTC):** 2026-01-01T00:00:00+00:00
- **HTTP status:** 200 | **TTFB:** 1.8 ms | **HTML:** 1180 bytes
- **Exit code:** 0

## Checks

| Check | Result | Summary |
|---|---|---|
| `http_and_links` | **PASS** | Landing HTTP 200; checked 1 internal link(s), 0 broken |
| `mobile_viewport` | **PASS** | viewport=OK; fixed-width overflow hazards=0 |
| `meta_and_schema` | **PASS** | Meta & JSON-LD valid |
| `speed_and_hygiene` | **PASS** | TTFB 1.8ms, HTML 1.2KB, 0 asset/error issues |
```

The numbers above are illustrative; see the test suite for real runs against a local server.

## Development

```bash
pip install -e ".[dev]"
pytest
ruff check src tests
mypy --strict src
```

## Licence

MIT. See [LICENSE](LICENSE).

## Deterministic AI & Visual Explainers Suite

- [site-qa](https://github.com/tinybigideas/site-qa) — stdlib-first website QA CLI with deterministic exit codes and JSON reports
- [lobe-market](https://github.com/tinybigideas/lobe-market) — adversarial multi-lobe evolution scored by deterministic verifiers
- [rsi-harness](https://github.com/tinybigideas/rsi-harness) — harness for recursive self-improvement loops
- [concept-gif](https://github.com/tinybigideas/concept-gif) — clean, minimal looping GIFs that explain technical concepts
- [trace-gif](https://github.com/tinybigideas/trace-gif) — animated traces of program and agent runs
- [diff-splice](https://github.com/tinybigideas/diff-splice) — deterministic diff splicing for code edits

Built by Craig Thomas — AI & Software Engineer in South Wales · [tinybigideas.com/craig-thomas](https://tinybigideas.com/craig-thomas)
