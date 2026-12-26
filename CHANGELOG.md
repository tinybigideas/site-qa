# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-12-25

### Added

- Optional security-header validation (`--check-security-headers`): warns when
  `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`
  or clickjacking protection is missing.
- AI-crawler `robots.txt` readiness check (`--check-robots-ai`): reports whether
  `OAI-SearchBot`, `ClaudeBot`, `PerplexityBot` and `GPTBot` are allowed, blocked
  or unspecified.
- JSON-LD structure validation (`--check-schema-structure`): warns about incomplete
  `FAQPage` question/answer pairs and empty `Service`, `ProfessionalService` or
  `LocalBusiness` fields.
- `--extra-checks` to enable all three optional checks, and `--strict-extra-checks`
  to treat their warnings as failures.
- Agent `SKILL.md` describing how an AI agent runs site-qa and reads exit codes and
  JSON reports.
- Suite cross-link footer in `README.md` linking the deterministic AI and visual
  explainer tools, crediting [tinybigideas.com/craig-thomas](https://tinybigideas.com/craig-thomas).
- Zero-CDN static QA gallery (`docs/qa_gallery.html`) showing four vertical site kits
  scoring 100/100 with 0 findings and a Netlify `_headers` file present.
- One-command release preflight (`scripts/release_check.py`) verifying ruff,
  `mypy --strict`, pytest, the MIT `LICENSE`, `SKILL.md`, `CHANGELOG.md`, the gallery
  (valid HTML, no external CDN assets, no privacy leaks) and a clean git tree.
- Tests for the release preflight (`tests/test_release_check.py`).

### Fixed

- `MedicalClinic` is recognised as a `LocalBusiness` subtype in JSON-LD checks
  (dogfooding patch).
- Playwright console errors now include the failing URL (dogfooding patch).

## [0.1.0] - 2026-12-25

### Added

- Initial command-line checker with zero required dependencies (Python 3.10+ stdlib).
- HTTP status and broken-link checks, internal by default and external with
  `--check-external`.
- Mobile viewport check, including fixed-width overflow hazards.
- Meta tag checks: title, meta description, single `<h1>`, canonical link and Open Graph.
- JSON-LD parsing and required-field checks for common schema.org types.
- Speed and hygiene checks: TTFB budget, HTML size budget, missing image `alt`,
  mixed content, and placeholder or error markers.
- Optional Playwright checks: desktop and mobile screenshots, mobile horizontal
  overflow, console errors and uncaught page errors.
- Regression gate against an earlier JSON report (`--baseline`).
- JSON and Markdown reports and exit codes 0 (pass), 1 (fail) and 2 (usage or runtime error).
- Composite GitHub Action (`action.yml`) and CI workflow.
- MIT licence.
