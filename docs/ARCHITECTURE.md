# Architecture

## Overview

```mermaid
flowchart LR
  subgraph Offline["Offline: ingestion pipeline (run by a maintainer)"]
    SRC["Bulletin pages and major map PDFs"] --> FETCH["Fetcher: robots.txt, 1 req/s, disk cache"]
    FETCH --> PARSE["Parsers: courses, programs, maps, Carolina Core"]
    PARSE --> CROSS["Cross-check bulletin against map"]
    OVR["Reviewed overrides"] --> CROSS
    CROSS --> JSON["data/catalog/YEAR/*.json (in git)"]
    CROSS --> DOCS["COVERAGE.md, DATA_DISCREPANCIES.md"]
    JSON --> VAL["Validation suite"]
  end
  subgraph Online["Online: the app"]
    JSON --> SEED["Seeder"] --> PG[("Postgres: catalog only")]
    PG --> API["FastAPI: parse, audit, graph, plan"]
    WEB["Next.js web app, student state in memory"] <--> API
  end
  PDF["Transcript PDF"] --> WEB
```

Two ideas shape everything:

1. **Requirements are data.** The auditor and planner know about tree nodes, filters and policies. They contain no program, subject or course names.
2. **Student data has nowhere to rest.** The API is stateless. There is no student table, no upload directory and no request-body logging.

## Repository layout

```
apps/api/        FastAPI service. Package `gamecock`
  gamecock/domain/      Pydantic models: catalog, requirement tree, transcript, audit, plan
  gamecock/transcript/  PDF text extraction and parser
  gamecock/audit/       Audit engine
  gamecock/planner/     Semester planner
  gamecock/graph/       Prerequisite graph builder
  gamecock/catalog/     Repository interface, file and Postgres implementations, seeder
  gamecock/http/        Routers, limits, security headers
apps/web/        Next.js + TypeScript
pipeline/        Fetcher, parsers, cross-check, COVERAGE.md generator. Package `pipeline`
data/catalog/    Versioned catalog JSON, one folder per catalog year
data/overrides/  Hand-reviewed corrections, each with a reason and a source
tools/           Synthetic transcript generator, metrics script
docs/
```

`pipeline` imports `gamecock.domain`, so the pipeline cannot write a shape the API cannot read.

## Data model

### Catalog files (`data/catalog/<year>/`)

| File | Contents |
|---|---|
| `courses.json` | code, title, credit range, parsed prerequisite and corequisite expression, cross-listings, Carolina Core outcomes, bulletin URL |
| `programs/<id>.json` | one program: metadata, requirement tree, policies, map semesters, sources, trust status |
| `carolina-core.json` | outcomes, minimum hours, approved and overlay courses |
| `manifest.json` | sources with URL, retrieval time and content hash; "data last updated" |

JSON in git is the source of truth: catalog changes get a readable diff and a review. Postgres is a serving copy rebuilt by the seeder. It gives indexed search over programs and courses across years and is where a future admin tool would write. Program trees are stored as JSONB, because they are always read whole.

### Requirement tree

Every node has `id`, `label`, optional `hours {min,max}`, `min_grade`, `note` and `sources`.

| `type` | Fields | Met when |
|---|---|---|
| `all` | `children` | every child is met |
| `any` | `n`, `children` | at least `n` children are met |
| `course` | `course` | that course, or a cross-listed equivalent, is applied with the minimum grade |
| `credits` | `hours`, `filter` | applied courses matching the filter total the hours |
| `count` | `n`, `filter` | `n` matching courses are applied |
| `attest` | `prompt` | the student states it is true, for example a placement score |
| `manual` | `reason` | never decided by the engine; shown as "needs advisor review" |

A `filter` selects courses by explicit list, subject and number range, Carolina Core outcome, exact credit hours, or a combination, with exclusions.

Top-level sections carry a `component`: `carolina_core`, `college`, `program`, `major`, `minor`, `concentration` or `elective`. Sharing policies refer to components, never to courses.

### Policies

`total_hours`, `gpa_rules` (scope and minimum), `residency`, `max_core_overlays`, and `sharing`: a list of component pairs that may not share a course. University defaults come from the published regulations; a program file can only add to them, with a source.

## Audit engine

Matching courses to requirements is an assignment problem. CSCE 146 may fit three slots; a greedy pass that takes the first can report a requirement as missing when a better assignment exists.

We solve it as a small integer program with OR-Tools CP-SAT:

- A Boolean per (transcript course, leaf) pair where the filter and grade allow it.
- Constraints for capacity, `any`/`n` choices, and each sharing policy.
- Objective, in order: satisfy the most requirement hours; prefer completed over in-progress courses; prefer the most specific leaf; then a stable tie-break.
- One worker and a fixed seed, so the same input always gives the same audit.

The solver only decides *which course goes where*. A separate evaluator then walks the tree with that assignment and produces statuses and explanations. An independent checker re-tests every policy on the result, in tests and at runtime, so a modelling mistake surfaces as an error and not as a wrong audit.

Statuses: `complete`, `in_progress`, `partial`, `not_started`, `needs_review`.

## Planner

Input: the audit, the graph, map semesters, preferences (start term, maximum credits, summers). Also CP-SAT:

- Each remaining requirement becomes a specific course, or a placeholder such as "Carolina Core AIU, 3 hours" when the choice belongs to the student.
- Hard constraints: prerequisites in an earlier term, corequisites in the same or an earlier term, published term restrictions, credit limit, no duplicate or cross-listed credit.
- Objective: fewest terms, then closeness to the official map, then balanced loads.

If no plan exists, the response names the constraints that conflict. Term offerings are only known where a source states them ("fall only"); otherwise the plan says the offering is unknown. Meeting times are not checked because there is no source we may fetch.

## Prerequisite expressions

Bulletin prerequisites are prose, for example "CSCE 215, C or better in CSCE 146". They are parsed into an and/or tree with grade and concurrency flags. Text the grammar does not cover is kept as an unparsed remainder, shown to the student, and counted in the coverage report. It is never dropped.

Current-edition prerequisites are used for every catalog year, because registration enforces current prerequisites, not those of the entry year. The UI says so.

## Transcript parsing

1. Reject by size, page count and magic bytes before parsing. Parse in a subprocess with a time limit.
2. Extract words with positions using `pdfplumber`, in memory.
3. A line-oriented state machine reads sections: transfer credit, institution terms, in-progress, totals.
4. Return course records only. Identity lines are discarded in step 3 and never placed in the result or in an error message.
5. Recompute hours and GPA and compare them with the printed totals. A mismatch is reported to the student, because it means something was misread.

The student reviews and can correct the parsed list before the audit.

## API

| Route | Purpose |
|---|---|
| `GET /api/v1/meta` | Catalog years, data dates, coverage summary |
| `GET /api/v1/programs`, `/programs/{id}` | Search and detail, by year |
| `GET /api/v1/courses`, `/courses/{code}` | Search and detail |
| `POST /api/v1/transcripts/parse` | PDF in, course records out |
| `POST /api/v1/audit` | Courses and programs in, audit out |
| `POST /api/v1/graph` | Nodes and edges for selected programs |
| `POST /api/v1/plan` | Audit inputs and preferences in, semester plan out |
| `GET /healthz` | Liveness and database check |

TypeScript types are generated from the OpenAPI document. CI fails if they are out of date.

## Security and privacy

- Untrusted PDFs: size and page limits, subprocess with timeout, no embedded-file or link handling.
- Access logs record method, route template, status and duration. No bodies, query values or filenames.
- `Cache-Control: no-store` on every student-data response. Strict CSP, no third-party scripts, no analytics.
- Student state stays in browser memory. Closing the tab clears it.
- Per-IP rate limit on parse, audit and plan.
- Containers run as non-root.

## Decisions

| Decision | Alternatives | Reason |
|---|---|---|
| CP-SAT for audit and plan | Greedy, max-flow, hand-written backtracking | Greedy gives wrong answers on overlaps. Flow cannot express "any n of" groups. CP-SAT covers both problems with one tested tool. |
| JSON in git as source of truth | Database first | Reviewable diffs, reproducible builds, validation in CI without a database |
| Python 3.14 | 3.12 | Every required package publishes 3.14 wheels (checked 2026-12-29); one version is used locally, in CI and in Docker |
| No course descriptions stored | Store full text | The University's copyright notice |
| Stateless, no accounts | Saved plans | Nothing to leak. Costs the student a re-upload per visit; local export covers most of that. |

## Answers to the spec's open questions

Numbers match [SPEC.md, section 10](SPEC.md#10-open-questions).

1. **Transcript tokens for `CR` and transfer grades.** Unknown until checked against a real transcript. Any grade in a transfer or exam section that is not a known failing or withdrawn code counts as earned credit, stays out of the GPA, and produces a notice when the code is not recognised. A minimum-grade rule that such a grade cannot prove becomes "needs advisor review".
2. **Refresh loses work.** Allowed: a print view, a warning before leaving, and export/import of a JSON file the student saves. The file has course records only. Nothing is written to browser storage.
3. **Where the engines run.** In FastAPI, statelessly, on course records without identifiers.
4. **Older years.** Requirements come from that year's major map. Prerequisites, course titles and Carolina Core lists come from the 2026-2027 bulletin, with a notice. Minors are offered only for years we have a source for.
5. **Minors and second majors in plans.** They fill free-elective slots first, then extend the plan. The solver does this through the fewest-terms objective, with no special case.
6. **CS and minor overlap.** Settled during M2 from the program pages and stored as sharing rules with sources.
7. **Credit load.** Default maximum 16, adjustable from 3 to 21 with a warning above 18. No minimum, because a final term can be light. Summers are off by default. The University sets limits by college, so the UI points to the advisor for overloads.
8. **Core effective terms.** A course counts for an outcome when it was taken in or after the effective term. Transfer and exam credit without a term is accepted with a note.

### Parsing in the browser instead of the API

Gemini's review of the fixed decisions suggested parsing PDFs in the browser so identifiers never leave the device. That is a real privacy gain. We keep server parsing for now: the brief fixes it, and one Python parser is easier to test and harden. The parser returns only `ParsedTranscript`, so it can move to the client later without touching the audit, graph or planner.
