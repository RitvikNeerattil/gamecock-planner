# Milestone plan

Each milestone ends with a reviewed merge to `main`, a push, and a CHANGELOG entry. "Done when" is the gate, not a wish.

| # | Milestone | Done when | Lead model | Reviewer |
|---|---|---|---|---|
| M0 | Plan: spec, architecture, sourcing, milestones | The four documents agree with each other | Gemini, Claude | GPT |
| M1 | Skeleton: API, web, Postgres, Compose, CI | `docker compose up` serves the app in a clean CI runner; lint, types and tests run on every push | GPT | Claude |
| M2 | Data core: domain models, fetcher, parsers, CS slice | CS B.S.C.S., both minors, Carolina Core, Founding Documents and all undergraduate courses load and pass validation; every rule of the three programs is checked by hand against the sources, and each program's trust level is justified in writing | Claude (models), GPT (pipeline) | Gemini, Claude |
| M3 | Transcripts: generator and parser | Exact rows and totals on fixtures written by a different model from the parser's author; every rejection case tested; no identity text in responses, errors or logs; exact-match rate measured on the generated set | GPT | Claude |
| M4 | Audit engine | Hand-written expected audits pass for CS and both minors, including `any` groups with a half-finished alternative, overlays, and residency that depends on the assignment; the checker finds no violations; repeated runs are identical | GPT | Claude |
| M5 | Web flow: upload, review, audit, graph | The main flow works on a phone and a laptop; graph has a non-visual equivalent | GPT | Gemini (UX), Claude |
| M6 | Planner | Plans satisfy every hard constraint and pass a re-audit with no supported requirement left unmet; impossible, conditional and search-limit cases are each tested | GPT | Claude |
| M7 | Coverage expansion | All bulletin undergraduate majors and minors, and all archived major maps, attempted; COVERAGE.md is generated from data | GPT | Gemini, Claude |
| M8 | Quality: end-to-end tests, accessibility pass, docs, deployment guide | E2E, automated accessibility checks and keyboard-only tests of the graph table and planner pass in CI; a written manual pass covers the accessibility tree and a 320 px viewport; README screenshots use synthetic data | Gemini (docs, critique), GPT | Claude |
| M9 | Public release audit | PUBLIC_RELEASE_CHECKLIST.md complete. Stop. The owner made the repo public early, after a secrets scan, so this audit now checks what is already public. | Claude | Gemini |

GPT reached its spend cap during M2 to M4. Gemini or Claude now do the work listed for GPT, and the other of the two reviews it. ORCHESTRATION.md records who did what.

M3, M4 and the M2 pipeline can run in parallel once the domain models are merged.

## Known risks

| Risk | Plan |
|---|---|
| Bulletin archive is off limits, so older years rest on major maps alone | Mark them single-source, never `verified`, and say so in the UI |
| The real transcript layout can only be modelled from documentation | Tolerant parser, totals reconciliation, manual correction, and a local-only checker the owner can run on a real transcript without committing it |
| Requirement footnotes are prose | `manual` nodes rather than guesses; the count per program is published in COVERAGE.md |
| No live section data | Stated in the UI; plans do not claim to avoid meeting-time clashes |
| Docker is not installed on the development machine | CI builds the images, starts the stack from a clean clone and smoke-tests it |
