# Changelog

Changes that have been merged to `main`, by milestone. Nothing has been released yet.

## Unreleased

### In progress

- M4: 15 expected degree audits, worked out by hand for invented students, to test the audit engine against. The audit design was also corrected.
- M5: plan for the web screens, accessibility and end-to-end tests.

### M3: Transcripts (2026-12-29)

- Generator for synthetic Banner transcripts, and a parser that reads a PDF in memory in a separate, limited process.
- `POST /api/v1/transcripts/parse`, with a clear error code for every rejection. Nothing is written to disk or logged.

### M2: Catalog data (2026-12-29)

- Data models for catalogs, requirement trees, student records and audit results.
- Pipeline that fetches official pages politely, parses them, cross-checks two sources and records every difference.
- 2026-2027 catalog: all undergraduate courses, the Computer Science B.S.C.S., the Data Science and Cybersecurity Operations minors, and an index of the other programs. Trust levels are still `ingested`: the rule-by-rule review for `verified` has not been done.

### M1: Skeleton (2026-12-29)

- FastAPI service, Next.js web app and Postgres, started together with Docker Compose.
- GitHub Actions: lint, type checks and tests for both apps, a check that the web app's API types match the API, and a smoke test of the Compose stack.

### M0: Plan (2026-12-29)

- Spec, architecture, data sourcing notes and milestone plan.
