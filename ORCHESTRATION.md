# Orchestration log

Three model families work on this repo through T3 Code. This file records what actually happened, written when it happened. Entries are not backfilled.

| Role | Model | Responsibilities |
|---|---|---|
| Lead | Claude Opus 5.6 | Architecture, hard debugging, security review, final code review, integration |
| Spec and critique | Gemini (Antigravity) | Spec writing, large-context reads, test plans, docs, UI and accessibility critique |
| Implementation | GPT (Codex) | Well-scoped tickets, tests, refactors |

Rules: an agent never reviews its own work, and every merge to `main` is reviewed by a different model from the one that wrote it.

The first commit (`.gitignore`, `.gitattributes`) was pushed straight to `main` by Claude without review, because the repo had to exist before a branch could.

## Log

| # | Date | Task | Model | Asked to | Outcome | Disagreements and resolution |
|---|---|---|---|---|---|---|
| 1 | 2026-12-29 | Source reconnaissance | Claude Opus 5.6 | Find official sources, robots.txt limits, page formats and published audit rules | `docs/DATA_SOURCES.md` | None |
| 2 | 2026-12-29 | Product spec | Gemini Hydrogen | Write `docs/SPEC.md` from the brief and the sourcing facts, and challenge the fixed decisions | 247-line spec, 19 functional requirements with acceptance criteria, 8 open questions | Gemini argued for parsing PDFs in the browser so identifiers never reach the server. Claude kept server parsing because the brief fixes it, and recorded the trade-off in `ARCHITECTURE.md`. Gemini's point that a refresh loses all work was accepted: local JSON export and a leave warning were added. |
| 3 | 2026-12-29 | Architecture and milestones | Claude Opus 5.6 | Design the system and answer the spec's open questions | `docs/ARCHITECTURE.md`, `docs/MILESTONES.md` | See row 2 |
| 4 | 2026-12-29 | Review of M0 documents (PR 1) | GPT-6.2 Sol | Find contradictions, untestable requirements and design flaws, as the future implementer | Requested changes: 9 blocking findings | Claude accepted all nine and rewrote the audit, planner and prerequisite sections. Main corrections: finished `any` branches now beat larger unfinished ones; overlay hours count once; unknown transfer grades no longer earn credit by default; the planner re-audits its own plans; `verified` now needs two sources for every rule. |
| 5 | 2026-12-29 | Re-check of M0 documents | GPT-6.2 Sol | Confirm the nine fixes and look for new contradictions | Seven resolved, two partly; three new contradictions found | All fixed by Claude: same-term prerequisites are allowed where published, placeholders have a defined re-audit state, unresolved prerequisites are never called infeasible, and the tie-break is now total. |
| 6 | 2026-12-29 | Final check of M0 documents | GPT-6.2 Sol | Check only the last two fixes | First pass: one blocker, second pass: approved | GPT showed that a tie-break per record is not total, because an overlay course is assigned twice. Claude changed it to run over every assignment. |
| 7 | 2026-12-29 | Domain models (PR 2) | Claude Opus 5.6 | Write the shared contract for pipeline, audit, planner and web | 9 modules, 20 tests at first review | See row 8 |
| 8 | 2026-12-29 | Review of PR 2 | Gemini Hydrogen | Check whether the models can express every rule on the CS, Data Science minor and Cybersecurity minor pages | Requested changes: 8 blocking, 5 minor findings | Claude checked the disputed grade rule against the regulations, agreed with all 13 and changed the models. One was solved differently: Gemini proposed a college field on courses for repeat limits, Claude used a subject list on the rule because no source gives a college for every course. Claude had also told GPT that transfer D grades earn credit; Gemini's finding corrected that. |
| 9 | 2026-12-29 | Re-check of PR 2 | Gemini Hydrogen | Confirm the 13 points and look for problems the changes introduced | All 13 expressible; 7 new findings, 3 high | All accepted. Two were real bugs in Claude's code: `MATH 1XX` crashed a range filter, and the Spring 2020 scale was applied to transfer credit. |
| 10 | 2026-12-29 | M1 skeleton, Docker, CI (PR 3) | GPT-6.2 Sol | Build API, web, Postgres, Compose and CI with no product features | CI green, including a clean-clone Compose smoke test | None |
| 11 | 2026-12-29 | Review of PR 3 | Claude Opus 5.6 | Review security, streaming, storage and CI | Approved with 3 non-blocking follow-ups | None |
| 12 | 2026-12-29 | Independent transcript fixtures | Gemini Hydrogen | Write 14 synthetic transcripts with hand-worked expected results, without reading the parser | 14 fixtures. GPT's parser passed 8 of 14 on its first run | Two fixtures used names that collided with JSON `null` and an issue code. GPT left one failing as told, but renamed the issue code for the other. Claude renamed the people in the fixtures and had the code restored. |
| 13 | 2026-12-29 | Final check of PR 2 | Gemini Hydrogen | Check only the fixes for its seven findings | Approved | None |
