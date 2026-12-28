# How Caudal was developed

[Español](HISTORY.es.md)

This document tells how version 1.0 came about, so that anyone who uses or reviews Caudal knows where it comes from.
It covers the road to version 1.0, first published on 26 December 2026.

## Who does what

- **The maintainer** decides what is built and in which order, approves each phase before it starts, answers the
  open decisions and tests every delivery on their own Home Assistant installation and devices (phone, tablet and
  computer). They have not written or reviewed the code.
- **An AI coding assistant** (Claude Code, by Anthropic) writes everything else: specification, code, tests,
  documentation and reviews. It works as a main session that follows the specification phase by phase and hands work
  to specialised agents, defined in `.claude/agents/`:
  - `arquitecto`: specification (`docs/SPEC.md`), data model and import profile schema;
  - `calculo-financiero`: valuation, FIFO cost, transfers, TWR and XIRR;
  - `backend`, `importacion` and `frontend-ha`: API and database, profile-driven importer, and interface and add-on;
  - `seguridad`: threat model and review of every change before it is merged;
  - `revisor`: independent review when each phase closes;
  - `apoyo`: invented demo data, documentation and changelog.

## Rules from day one

The rules in `CLAUDE.md` were set before any code was written and have been applied to every change:

- **No real data in the repository.** The maintainer tests with their real files only on their own machine, in a
  folder that is never versioned; tests, demo and documentation use only invented data. `gitleaks` runs before every
  commit.
- **No bank formats in the code**: each format is a declarative profile the user creates.
- **Accuracy**: amounts in `Decimal`; return calculations are checked against hand-computed cases and against an
  independent oracle on the demo.
- **Security**: every uploaded file is treated as hostile; strict CSP, CSRF, own authentication or Home Assistant's
  proxy, unprivileged container. A high or critical finding of the security review blocks the merge.

## Stages

| Stage | Dates (2026) | What was done |
| --- | --- | --- |
| Phase 0 | 19-20 Dec | Specification, threat model, profile schema and demo data generator. The maintainer answered the open decisions (user levels, price providers, community profiles). |
| Phases 1 to 6 | 20-21 Dec | Core and calculation engine; price providers; profile importer; positions and reconciliation; income, expenses and savings; Spanish and English interface, add-on, Docker and MQTT; hardening, end-to-end tests and documentation. Each phase closed with green tests, a security review, an independent review and the maintainer's approval. |
| 0.1.0.dev1 to dev15 | 22-24 Dec | Fifteen test deliveries installed by the maintainer on their Home Assistant. Each one picked up what they found while using it: new features, fixes and usability improvements. dev15 closed with a five-round audit by three agents (attacker, expert and developer) against a local instance with invented data. |
| 1.0.0rc1 | 24 Dec | First release candidate: rewritten documentation, interest withholding, tablet layout fixes and category suggestions from a small local model. |
| 1.0.0rc2 | 24 Dec | Urgent fix: Home Assistant backups of the earlier versions did not include the database. It was found while testing restores before 1.0. |
| 1.0.0rc3 | 24 Dec | The improvements asked for after testing rc1 (taxes by country, review list, checks with the bank, pending tray, Safari), safer copies during updates, an optimisation pass and a security audit in rounds until one round finds nothing new. |
| 1.0.0rc4 | 25 Dec | Visual review approved, screens to import Portfolio Performance files and price CSV files, new logo. |
| 1.0.0rc6 | 25 Dec | Bulk acceptance of units, a community catalog of import profiles, a search for new profiles, fixes to thousands separators in forms, illustrated manual. |
| 1.0.0rc7 | 25 Dec | Correct interest and fees on the page of a cash account, warning when a withholding does not match the usual one, a chapter with every warning, licences of the included software. |
| 1.0.0 | 26 December 2026 | First public release. |

## How it was tested

- About 8,000 automated tests: unit, property-based (`hypothesis`), fuzzing of the file readers, API, migrations,
  backup and restore, and end-to-end with a browser at several screen sizes.
- Static and dependency analysis: ruff, strict mypy, bandit, semgrep, pip-audit, gitleaks and Trivy.
- Security audits by AI agents, attacking only local instances with invented data.
- Real use by the maintainer, with their data, on their installation. Their data has not entered the repository.

## Limits of this process

Everything above was done or checked by an AI, except the maintainer's usage tests. No person has audited the code.
See the [disclaimer](../README.en.md#disclaimer).
