# Changelog

Changes that have been merged to `main`, by milestone. Nothing has been released yet.

## Unreleased

### M9: Release audit (2026-12-30)

- PUBLIC_RELEASE_CHECKLIST.md with the results of the audit, a license recommendation and what the owner has to decide.

### M8: Quality and documents (2026-12-30)

- README with screenshots, a deployment guide, an accessibility report and resume notes.
- An invented transcript in `demo/` to try the app with.
- A course in the graph drawing is always in sight while it has the keyboard focus.

### M7: Coverage (2026-12-30)

- 209 of the 216 programs of the 2026-2027 bulletin, each major compared with its major maps. The 213 differences are listed and none is resolved, so no program is marked verified.
- Plans for every program: a new student in any of the 209 programs gets a plan, and the slowest plans take about half as long.
- Seven earlier catalog years, 2019-2020 to 2025-2026, from their major maps. They have one source and no minors, and the app says so.
- Plans that follow the major map and the total hours of the concentration a student picks, in every year.
- A course that the student puts in a slot of the plan is checked against what the slot accepts.

### Request limits (2026-12-30)

- A limit on requests per client and on how many audits and plans run at once, with a clear message in the web app when either is reached.

### M6: Semester plans (2026-12-30)

- Planner that extends the audit model, so a plan is built and checked with the same rules. It follows the official major map where there is one, and respects prerequisites, seasons and the student's course load.
- `POST /api/v1/plan` and a check for plans the student edits. A plan step in the web app.

### M5: API and web app (2026-12-30)

- Routes for programs, courses and the prerequisite graph.
- Web flow: upload a transcript, correct what was read, choose programs, read the audit and explore the graph. Student data stays in the browser's memory.

### M4: Degree audit (2026-12-30)

- Audit engine that assigns courses to requirements with a solver, applies sharing, overlay, GPA, repeat and residency rules, and hands every unclear rule to an advisor.
- 15 audits worked out by hand for invented students, all matched, and a comparison with an exhaustive search on random small catalogs.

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
