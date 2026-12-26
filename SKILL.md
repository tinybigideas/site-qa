---
name: site-qa
description: Use when an AI agent needs to check a web page deterministically for broken links, mobile viewport problems, missing meta tags, JSON-LD structured-data issues, slow responses, placeholder text, security headers, AI-crawler robots.txt rules, or visual/console errors, and decide pass or fail from exit codes and JSON rather than judgement.
---

# site-qa: deterministic website QA

site-qa is a stdlib-first command-line checker for web pages. Core checks need only Python 3.10+; Playwright browser checks are optional. Every decision comes from the exit code and the JSON report, so an agent never has to judge a page by eye.

## Rules

- Read the result from the exit code and the JSON report, not from the page text.
- Exit codes: 0 = pass, 1 = one or more checks failed or a baseline regression, 2 = usage or runtime error (bad arguments, unreachable target, HTTP 5xx, unreadable baseline).
- Checks are read-only GET requests. Do not deploy, edit or publish the site being checked.
- Do not loosen budgets or disable checks to make a failing page pass. Fix the page, then re-run.
- Optional checks only warn by default; add the matching strict flag when warnings must fail the run.

## Steps

1. **Install**
   ```bash
   pip install "site-qa @ git+https://github.com/tinybigideas/site-qa.git"             # core checks
   pip install "site-qa[playwright] @ git+https://github.com/tinybigideas/site-qa.git" # optional browser checks
   playwright install chromium         # only for --playwright
   site-qa --version
   ```

2. **Run the core checks**
   ```bash
   site-qa --url https://example.com --json-out report.json --md-out report.md --quiet
   echo "exit=$?"
   ```
   Core checks: `http_and_links`, `mobile_viewport`, `meta_and_schema`, `speed_and_hygiene`.

3. **Read the JSON report**
   ```bash
   python3 -c "import json; r = json.load(open('report.json')); print(r['status'], r['exit_code']); [print(c['name'], c['passed'], c['summary']) for c in r['checks']]"
   ```

4. **Add the optional checks when relevant**
   ```bash
   site-qa --url https://example.com --extra-checks --json-out report.json --quiet
   ```
   - `--check-security-headers`: warns on missing HSTS, `X-Content-Type-Options: nosniff`, `Referrer-Policy` or clickjacking protection.
   - `--check-robots-ai`: reports whether OAI-SearchBot, ClaudeBot, PerplexityBot and GPTBot are allowed, blocked or unspecified in robots.txt.
   - `--check-schema-structure`: warns on incomplete FAQPage question/answer pairs and empty Service, ProfessionalService or LocalBusiness fields.
   - `--extra-checks` turns on all three; `--strict-extra-checks` makes their warnings fail the run.

5. **Gate a change against a baseline**
   ```bash
   site-qa --url https://staging.example.com --baseline previous-report.json --json-out report.json --quiet
   ```
   Fails (exit 1) if a check that passed before now fails, or if error counts rise.

6. **Tune budgets for slow or cold sites**
   ```bash
   site-qa --url https://example.com --warmup --max-ttfb-ms 2000 --max-links 80 --check-external
   ```

7. **Optional real-browser checks**
   ```bash
   site-qa --url https://example.com --playwright --screenshot-dir screenshots --json-out report.json
   ```
   Adds desktop (1440x900) and mobile (390x844) screenshots, mobile horizontal overflow, and console or page errors.

8. **Use it in CI**
   ```yaml
   - uses: tinybigideas/site-qa@v0.2.0
     with:
       url: https://example.com
       warmup: "true"
   ```
   The composite action writes the Markdown report to the job summary and fails with the site-qa exit code.

## Verify the tool itself

```bash
pip install -e ".[dev]"
pytest -q
ruff check src tests
mypy --strict src
```

See [README.md](README.md) for the full flag list and JSON-LD rules.
