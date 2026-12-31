# Resume notes

Facts about this project for whoever writes a resume or a portfolio page. Every number was measured on the date shown, and none is an estimate. The app has no known users and has not been deployed, so do not claim either.

## What it is

Gamecock Planner is a web app for undergraduates at the University of South Carolina (Columbia). It reads an unofficial transcript PDF, audits majors, minors and the Carolina Core against official requirements, draws the prerequisite graph and builds semester plans. It is an unofficial project, and nobody at the University has reviewed it.

- Code: https://github.com/RitvikNeerattil/gamecock-planner (public)

## Stack

- **Web:** Next.js 16, React, TypeScript, React Flow, Vitest, Playwright with axe
- **API:** Python 3.14, FastAPI, Pydantic, SQLAlchemy, Postgres 17, OR-Tools CP-SAT, pdfplumber
- **Pipeline:** Python, BeautifulSoup, pdfplumber
- **Delivery:** Docker Compose, GitHub Actions

## Architecture highlights

- **Requirements are data.** One tree format holds every program. The audit and planner contain no program or course names.
- **An audit is an optimization problem.** A CP-SAT model assigns each course to requirements under overlap, repeat, grade and residency rules. A separate checker verifies every result.
- **The planner extends the audit's model** with terms, prerequisites and course load, and every plan is audited again from scratch before it is shown.
- **The catalog comes from a repeatable pipeline** that reads bulletin pages and major map PDFs, compares them and lists every difference. Unclear rules become questions for an advisor.
- **Student data is never stored.** PDFs are parsed in memory in a separate process with limits on time, size and pages. The API is stateless.

## Measured numbers

| What | Number | How and when |
|---|---|---|
| Automated tests | 620 API and tools, 288 pipeline, 142 web unit, 9 browser tests at 2 screen sizes | Collected on 2026-12-31 |
| Line coverage | 96% of the API and tools, 75% of the pipeline | pytest-cov, 2026-12-31. The web app was not measured |
| Programs, 2026-2027 | 209 of 216 majors and minors | [COVERAGE.md](COVERAGE.md) |
| Catalog years | 8. The seven older ones hold 85 to 96 majors each, 629 in all, and no minors | COVERAGE.md |
| Course records | 5,093 | COVERAGE.md |
| Programs marked `verified` | 0. All are `ingested` | COVERAGE.md |
| Differences found between official sources | 213, all open | [docs/DATA_DISCREPANCIES.md](docs/DATA_DISCREPANCIES.md) |
| Audit accuracy | 15 of 15 audits, worked out by hand by a different model, matched | `apps/api/tests/audit/test_official_cases.py`. They cover Computer Science B.S.C.S., the Data Science minor and the Cybersecurity Operations minor |
| Plans | 830 of 838 programs across 8 years. The other 8 are Geological Sciences in each year, which needs a summer term | A new student in each program with default settings, which leave out summers, 2026-12-31. A minor was planned together with the History major |
| Plan time, 2026-2027 | median 4.7 s, 90th percentile 8.0 s, slowest 23.6 s | `python -m tools.measure_plans --year 2026-2027 --workers 6`, 2026-12-31, on the computer below while it also ran other checks |
| Transcript parsing | 200 of 200 invented transcripts and 1,142 of 1,142 course records read exactly | `python -m tools.transcripts.measure -n 200 --workers 2`, 2026-12-30 |
| Transcript time | median 2.9 s, 95th percentile 4.3 s | The same run, with one new process for each PDF. The run in PR 4 on the same computer, with 8 at once, took 0.549 s and 0.679 s |

The computer: Windows 11, Python 3.14.3, 20 logical processors.

Handle these with care:

- "Audit accuracy" is 15 cases with invented students. It does not say how accurate the audit is for all 209 programs.
- Parsing stops after 5 seconds. On 2026-12-30 the computer started processes slowly, and with 8 transcripts at once 40 and 53 of the 200 ran out of time. The code of the earlier, fast run was just as slow that day. The app parses at most two at a time.
- The synthetic transcripts follow the general layout of Banner transcripts. The parser has not been tested on a real USC transcript, and the success rate does not carry over to one.

## How AI was used

Claude (Opus 5.6) led the project. GPT (6.2 Sol, 6.3 Astra) and Gemini (Hydrogen) worked as separate agents through T3 Code. The owner set the goals, the rules and the priorities, and made the decisions that [ORCHESTRATION.md](ORCHESTRATION.md) credits to them.

- Every pull request merged to `main` was reviewed by a different model from the one that wrote it. The one exception is the first commit, which held two Git settings files.
- 16 pull requests were merged by 2026-12-30.
- The plan gave each model a role: Claude architecture and reviews, Gemini specification, documents and critique, GPT implementation. In practice GPT and Gemini both ran into usage limits, so Claude wrote most of the later code and the other two reviewed it.
- Reviews found real errors. Some examples:
  - Gemini's counterexamples showed twice that the audit's objective reported the wrong remaining hours. The third version was checked by exhaustive search.
  - Gemini found that Claude's GPA check accepted a real error of 0.01.
  - GPT found that the request limits trusted an address header that any visitor can write.
  - The catalog needed six reviews by two models before it was merged.
