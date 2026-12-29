# Milestone plan

Each milestone ends with a reviewed merge to `main`, a push, and a CHANGELOG entry. "Done when" is the gate, not a wish.

| # | Milestone | Done when | Lead model | Reviewer |
|---|---|---|---|---|
| M0 | Plan: spec, architecture, sourcing, milestones | The four documents agree with each other | Gemini, Claude | GPT |
| M1 | Skeleton: API, web, Postgres, Compose, CI | `docker compose up` serves the app in a clean CI runner; lint, types and tests run on every push | GPT | Claude |
| M2 | Data core: domain models, fetcher, parsers, CS slice | CS B.S.C.S., both minors, Carolina Core and all undergraduate courses load and pass validation; CS checked against bulletin and map | Claude (models), GPT (pipeline) | Gemini, Claude |
| M3 | Transcripts: generator and parser | Synthetic set covers AP, transfer, in-progress, repeats and withdrawals; parse success rate is measured | GPT | Claude |
| M4 | Audit engine | Hand-written expected audits pass for CS and both minors; policy checker finds no violations | GPT | Claude |
| M5 | Web flow: upload, review, audit, graph | The main flow works on a phone and a laptop; graph has a non-visual equivalent | GPT | Gemini (UX), Claude |
| M6 | Planner | Plans satisfy every hard constraint on the synthetic set; impossible cases explain why | GPT | Claude |
| M7 | Coverage expansion | All bulletin undergraduate majors and minors, and all archived major maps, attempted; COVERAGE.md is generated from data | GPT | Gemini, Claude |
| M8 | Quality: end-to-end tests, accessibility pass, docs, deployment guide | E2E and automated accessibility checks pass in CI; README screenshots use synthetic data | Gemini (docs, critique), GPT | Claude |
| M9 | Pre-public audit | PUBLIC_RELEASE_CHECKLIST.md complete. Stop. Repo stays private. | Claude | GPT |

M3, M4 and the M2 pipeline can run in parallel once the domain models are merged.

## Known risks

| Risk | Plan |
|---|---|
| Bulletin archive is off limits, so older years rest on major maps alone | Mark them single-source, never `verified`, and say so in the UI |
| The real transcript layout can only be modelled from documentation | Tolerant parser, totals reconciliation, manual correction, and a local-only checker the owner can run on a real transcript without committing it |
| Requirement footnotes are prose | `manual` nodes rather than guesses; the count per program is published in COVERAGE.md |
| No live section data | Stated in the UI; plans do not claim to avoid meeting-time clashes |
| Docker is not installed on the development machine | CI builds the images, starts the stack from a clean clone and smoke-tests it |
