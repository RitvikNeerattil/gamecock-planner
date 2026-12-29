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
| 14 | 2026-12-29 | Review of the transcript parser (PR 4) | Claude Opus 5.6 | Review correctness, privacy and resource limits | Changes requested. Claude reproduced courses dropped without a warning and credit removed from repeatable topics courses. After GPT added harder generated cases, it reported that its pre-fix parser read 161 of 200 transcripts | None |
| 15 | 2026-12-29 | Merge of PR 3 | Claude Opus 5.6 | Bring the branch up to date with the domain models and merge | All CI jobs passed on the merged head. Merged | None |
| 16 | 2026-12-29 | Parser fixes (M3), audit engine (M4), catalog pipeline (M2) | GPT-6.3 Astra (M3, M4), GPT-6.2 Sol (M2) | Implement three tickets in parallel | All three stopped unfinished at the workspace's Codex spend cap. Claude scanned the uncommitted work for secrets and pushed it unchanged as WIP commits | None |
| 17 | 2026-12-29 | UI, accessibility and end-to-end test plan | Gemini Hydrogen | Plan the screens, accessible graph and planner, colours and tests, and list contradictions in the docs | docs/UI_PLAN.md, with 10 open questions. Claude recomputed the 21 contrast ratios it checked and all matched | Claude answered the questions in ARCHITECTURE.md and removed one privacy claim ("sent over HTTPS") that depends on the host |
| 18 | 2026-12-29 | Check of the first catalog build against the official pages | Claude Opus 5.6 | Compare the CS degree, both minors, the Core list and CS prerequisites by hand with the bulletin and the major map | All 289 Core course tags match. Not usable yet: the saved files cannot be loaded, prerequisites with semicolons were left as text, and the CS rule against sharing courses with a minor is missing | None |
| 19 | 2026-12-29 | Review of the unfinished audit engine | Claude Opus 5.6 | Read the code, run its checks, and run synthetic CS students through it on a scratch copy of the catalog | Lint and types pass, one test fails. Twelve audits took 0.08 to 0.30 s each | The failing test and Claude's own objective order disagreed. The test was right about what a student needs, so Claude changed the design |
