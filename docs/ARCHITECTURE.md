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
| `carolina-core.json` | outcomes, minimum hours, founding documents and integrative courses |
| `regulations.json` | university-wide residency, sharing and repeat rules |
| `discrepancies.json` | differences between official sources, open or resolved with evidence |
| `evidence/<id>.json` | what each source printed: the published hours, the bulletin's copy of the maps and the major maps, before anything was combined |
| `core-evidence.json`, `validation.json`, `applied-overrides.json` | Core lists as printed, findings of the validation step, and the reviewed corrections in use |
| `program-index.json`, `skipped.json` | every bulletin program with its trust level, and the reason for each one left out |
| `manifest.json` | sources with URL, retrieval time and content hash; "data last updated" |

JSON in git is the source of truth: catalog changes get a readable diff and a review. Postgres is a serving copy rebuilt by the seeder. It gives indexed search over programs and courses across years and is where a future admin tool would write. Program trees are stored as JSONB, because they are always read whole.

### Requirement tree

Every node has `id`, `label`, optional `hours {min,max}`, `min_grade`, `note` and `source_ids`, which it inherits from its parent when omitted. `co_satisfy` marks a rule that may reuse a course applied elsewhere and adds no hours, such as the founding documents and integrative course rules. `applied_in`, on a `count` node, accepts only courses that the same program also applies to that component, as when one of a major's courses has to fulfill the Core. `core_area` names the Carolina Core area of a block, which lets a course required by name take part in an overlay. `fallback` marks a published substitution, used only when its siblings do not fit and always reported to the student.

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

Top-level sections carry a `component`: `carolina_core`, `college`, `program`, `major`, `minor` or `elective`. Sharing policies refer to components, never to courses.

### Policies

`total_hours`, `gpa_rules` (scope and minimum), `residency`, `max_core_overlays`, and `sharing`: a list of component pairs that may not share a course. University defaults come from the published regulations; a program file can only add to them, with a source.

## Audit engine

Matching courses to requirements is an assignment problem. CSCE 146 may fit three slots; a greedy pass that takes the first can report a requirement as missing when a better assignment exists. We solve it as a small integer program with OR-Tools CP-SAT.

**Variables.** One Boolean per (course record, leaf) pair where the filter and grade allow it. One Boolean per node for "complete", and one per child of an `any` node for "active".

**Hours.** A leaf has a demand. Applied hours are capped at the demand, so a surplus never shows as extra progress. A course is atomic: its hours go to one leaf, except where an overlay or a sharing rule allows a second use.

**Overlays and totals.** Outcome matches and earned hours are separate. An overlay course satisfies two outcomes but adds its hours once to the Carolina Core total and once to the degree total. A course that a program requires by name takes part in an overlay through the `core_area` of the block around it, never on its own. A Core rule that adds no hours of its own, such as information literacy met by ENGL 102, still uses one of the two overlays.

**`any` groups.** An active group has exactly `n` active children, an inactive one has none. An `optional` child can never be one of the `n`. Only active children contribute progress, and the group is complete when `n` active children are complete. A finished 3-hour branch therefore beats an unfinished 9-hour branch. A child that only an advisor can settle (a `manual` node, or a grade such as S against a C minimum) is active only when there are too few others.

**Sharing rules** are scoped to a program instance, so two majors are never confused with two components of one degree.

**Assignment-dependent policies**, such as half of the major hours in residence, are obligations inside the model, not checks made afterwards. Otherwise a valid allocation could be missed.

**Objective**, solved one level at a time, fixing each optimum before the next:

1. Most named courses of the majors in place: always-required leaves that name one course and hold it. Only that course can fill such a leaf, and it usually cannot be retaken, so using it elsewhere would make the degree impossible to finish. Without a major, the minors' named courses count here.
2. Least structured work left, in hours:
   - A credit-hours leaf leaves its demand minus its applied hours. A named course or count leaf leaves the hours of each course still missing, so a filled place leaves nothing even when the course is short. An `all` group leaves the sum of its required children.
   - An active `any` group leaves the sum over its `n` active children. Undecidable children are active only when there are too few others.
   - A group with published minimum hours adds its shortfall minus the work still left inside it, free electives included. Two short courses can fill a "take two" rule and still miss the block's six hours.
   - A threshold policy adds its shortfall minus the structured work still left in its own scope, and never less than zero. The scope is the Core for the Core minimum, and the major or minor for its residency share.
   - For a residency share `s`, the USC hours needed are the larger of `s × demand` and `s / (1 - s) × transfer hours applied`. The second term matters because each added USC hour also raises the total. With a share of one half, 6 transfer hours need 6 USC hours, not 3.
   - `fill_to_total` leaves are not counted here. Such a leaf takes what is still needed for the degree total, or for the published hours of a group around it.
3. Least structured work left in majors, when the student also has a minor. If one course could finish either, it finishes the degree, so a minor never undoes a finished major.
4. Least hours short: of the degree total, plus the free electives still to take. The second part matters when a group's published hours ask for more free electives than the degree total does.
5. Least hours short of the degree's residency minimum, or of a quarter of the degree when that is more. When both finished USC and transfer credit could fill the electives, enough USC credit is applied to show the residency the student really has. This is a level of its own, because one hour of each is not a fair trade: a short USC course would push out the transfer course that finishes the degree total.
6. Fewest published substitutions.
7. Least use of in-progress courses, counted double outside free electives. Finished work fills the requirements and pending work the electives.
8. The most specific leaves. Free electives score nothing: rewarding them would pack in as many short courses as fit, which means nothing to a student and is slow to prove.
9. A tie-break over (record id, node id) in sorted order. Any answer here is equally good by every rule above, so it only has to be repeatable. It keeps the best answer found within a small deterministic limit, without a proof.

Counting completed obligations first looks natural but is wrong. It moves a course out of the leaf that names it to finish a bigger block, and the student is told more hours remain than do. Tests must cover: a named course against a larger block, a policy that competes with an overlay, transfer credit that would break a residency share, free electives against an `any` group, and an `any` group against named courses.

**Determinism.** Inputs are sorted first. One worker, a fixed seed and a deterministic work limit, not a wall-clock limit. One limit covers levels 1 to 8 together. If it is reached without proof of optimality, the audit returns an error and not a possibly wrong answer.

**Retakes.** Credit is given once per course. When a passed course is being retaken, both attempts are in the model and at most one is used. The finished attempt wins unless the new one leaves less work, for example when a requirement needs a C and the old grade is a D. A D that is good enough keeps its credit.

**Speed.** The search starts from an easy solution (each named course in its place, nothing else applied), and each level starts from the answer before it. The LP relaxation is set to its strongest level. Without these, some real programs reached the limit.

**Checks.** On small random catalogs, levels 1 to 8 are compared with an exhaustive search that shares no code with the engine. The same search confirms that "only advisor decisions are left" is claimed exactly when it is true.

**Program GPA** covers the courses named by the alternatives in use, plus the courses applied to them. The audit lists other attempts the published scope might cover and tells the student to ask. If those attempts could change whether the minimum is met, the result is left open for an advisor.

The solver only decides which course goes where. A separate evaluator walks the tree with that assignment and writes statuses and explanations. An independent checker then re-tests every policy, in tests and at runtime.

Statuses: `complete`, `in_progress`, `partial`, `not_started`, `needs_review`. A rule or program is `needs_review` only when advisor decisions are all that is left. If work would remain even with every open question approved, it is `partial` or `not_started`. This is proved, not estimated: when a question is open, the audit is solved a second time with every such grade accepted and every `manual` rule met, and a rule needs review when that best case settles it. Rules cannot be judged one by one, because one course may be wanted in two places. A program that is finished today stays finished in the best case. A group's published hours are not enforced in the best case when a `manual` rule inside it was accepted, because nobody knows its hours.

**Residency** has two parts: the overall share taken at the University, which we compute, and the rule that the *last* 25% is taken there, which depends on the order of terms. That rule cannot hold with less than a quarter of the degree in USC credit, so fewer hours are work left. With enough hours it is an advisor item when transfer credit exists.

## Prerequisite evaluation

The graph, audit and planner share one evaluator. Given the courses known by a term, it returns:

| Result | Meaning |
|---|---|
| `confirmed` | Met by finished courses |
| `conditional` | Met only if in-progress or planned courses end with the needed grade |
| `unresolved` | Depends on a condition we could not structure |
| `unmet` | Not met |

A course in progress in spring never satisfies a prerequisite for another spring course unless concurrency is allowed. Corequisite edges are kept apart from prerequisite edges, and mutual corequisites are placed as one group, so they do not form a cycle.

**Map conflicts.** The bulletin and a program's official major map can disagree. The bulletin asks for MATH 111 or MATH 115 before or with CSCE 145, but the Computer Science map puts CSCE 145 beside MATH 141 and never lists the other two. We cannot tell which source is wrong, so nobody is told they are blocked. When a selected program's own map schedules a course whose printed prerequisite is `unmet` by the map's earlier or same-term courses, that prerequisite counts as `unresolved` instead of `unmet`, with a note. `gamecock/prereq/map_conflicts.py` finds these courses for the graph and the planner. Map courses count as passed with a high grade, two courses in one map item are alternatives and never meet each other's prerequisites, and a placeholder such as "Carolina Core SCI" meets nothing.

## Prerequisite graph

`POST /api/v1/graph` takes the same inputs as an audit and rejects the same bad ones. It has no solver.

**Which courses are drawn**

1. Every course the selected programs name, including program prerequisites. A course is `required` when no alternative exists.
2. Every course the student has, is taking, or has with an unconfirmed grade.
3. The prerequisites and corequisites of those courses, followed downwards. Two cases stop early, because following them adds many courses nobody needs:
   - If a group already contains a course from 1 or 2, its other alternatives are drawn, but their own prerequisites are not followed.
   - A finished course adds no new courses. Its prerequisites no longer matter.

A picked option replaces its siblings, and a confirmed `attest` option settles its choice, as in the audit.

**Long choices are lists.** A choice is drawn when it has at most 8 options, or its filter only names at most 8 courses. Anything else, such as "any CSCE 500 or higher" or a Carolina Core outcome, goes in `lists` with its rule in words, the number of matching courses and the first 100 codes. The rest can be read from `GET /api/v1/courses`. For the Computer Science degree this gives about 70 courses and 10 lists, or about 40 courses once the student picks plain major electives and confirms language placement.

**Nothing is dropped without a trace.** `GraphNode.groups` holds every printed group in words with its status, including text we could not structure and number ranges. A group is drawn whole or not at all: `drawn` is false when it names no course or one of its courses is not in the graph, so a half-drawn "or" can never look like the full rule. "(A and B) or C" becomes the groups "A or C" and "B or C". A condition that would need more than 32 groups is one undrawn group.

**Status**

| Status | Meaning |
|---|---|
| `complete` | Finished with the grade the program asks for. A required use sets the minimum; if every use is optional, the easiest one does |
| `in_progress` | On the transcript as in progress |
| `available`, `conditional`, `needs_review`, `locked` | The shared evaluator's `confirmed`, `conditional`, `unresolved`, `unmet`, for the term after everything on the transcript |

- Unparsed text gives `needs_review`, unless the student already meets a printed alternative to it ("MATH 142 or equivalent" with MATH 142 passed).
- Where the bulletin allows the same term, a course can rest on another that the student could also take next, but its status is never better than the other's. The note names the partner. So a lecture and lab that need each other are both available.
- Courses that need each other in different terms, with no alternative, can never be taken as printed. They are `needs_review` with a note. An ordinary cycle with another way in is just `locked`.
- A course missing from the catalog is a node without hours, `needs_review` unless the student has it.

Cross-listed codes share one node, under the code a program uses, else the student's. `depth` is the longest chain of drawn prerequisites, and courses in a cycle share a depth.

## Planner

The planner receives the requirement tree, not a list of missing courses, so it chooses between alternatives and schedules them together. If course A is fall-only and B is not, it can pick B.

- **One model.** The planner extends the audit's own CP-SAT model. Each course that could help, and each choice left open, is a possible record with a term. So sharing rules, overlays, residency and totals are written once, and a plan cannot read them differently from an audit.
- **What may be planned.** Courses the requirements name, courses those need first, and placeholders. A list of more than 12 courses, a subject range or a Core outcome becomes placeholders of 3 hours, or of the published course size. A course already credited is offered again only after a grade below C. When a prerequisite accepts any course in a range, up to 12 courses from it are offered, those the student is ready for first, and the plan lists the others. Core credit that takes effect after the plan starts is not relied on, except for a course locked in a later term.
- **Placeholders.** A choice that belongs to the student, such as "Carolina Core AIU, 3 hours", stays a placeholder tied to one requirement node. No other node gets credit for it. Any placeholder makes the plan `conditional`. A named course is picked over a placeholder only when it saves hours, for example when one course meets both GHS and Founding Documents. The other courses that would do are listed on it. A `manual` item with `places` gets one placeholder for each course that the student's leftover credit does not fill.
- **Concentrations.** Many majors print one map for each concentration, sometimes with its own total. `Program.concentration_maps` ties such a map to the requirement nodes of the concentration, and `select_programs` swaps in the map and total of the one the student picked. The audit, the plan and the graph all go through it. An option can hold smaller ones, such as the emphases and instruments of Music Education, and a map belongs to the innermost option its title names. When several maps fit one option and nothing inside it tells them apart, none is used. A map can narrow a total that the bulletin prints as a range, and never changes a single number. A concentration that a major only offers becomes required once the student picks it. When the student has not picked one and there are too many to search at once, the plan follows the one their credit goes furthest in, and says so.
- **Courses the student puts in a slot** are checked against the slot's courses, subjects and hours, and an edited plan needs changes when a slot is empty or its courses together have too few hours. A course that another planned course needs does not fill a slot by itself when the map does not say what the slot is for.
- **Hard constraints:** prerequisites in an earlier term, or in the same term where the published rule allows concurrent enrollment; corequisites in the same or an earlier term; published term restrictions, from the bulletin or else the major map; maximum credits, counting courses already in progress in that term, and counting a course in full even when only part of it earns degree credit; no duplicate, cross-listed or mutually exclusive credit; locked placements and terms. A locked choice must fill its requirement, so more locked choices than it has places for are `infeasible`.
- **Prerequisites we cannot fully read.** Unreadable text never blocks. "MATH 142 or equivalent" is met by the equivalent only when MATH 142 is not in the plan; if it is, it comes first. A course mentioned in unreadable text is placed earlier when there is room.
- **When the official map disagrees.** If a program's own map schedules a course without meeting its printed prerequisite, that prerequisite is `unresolved`, and the plan says so. Corequisites still hold. Example: the bulletin asks for MATH 111 or 115 with CSCE 145, but the CS map pairs it with MATH 141.
- **Published substitutions** (`fallback`) are not offered at first. Only when no plan fits, or when one would leave published hours short that a substitution could fill, is the search repeated with them. So a substitution is never made just to save a term.
- **Objective**, one level at a time:
  1. Fewest terms. We try the smallest number of terms the hours allow, then one more, until a plan fits. If a shorter length was not ruled out in time, the plan says that a shorter one may exist.
  2. Fewest published substitutions, then fewest hours, then fewest prerequisites left to confirm, then fewest courses picked for the student.
  3. Courses mentioned in unreadable prerequisites first.
  4. Closest to the official map, counted from the first map term with work left. When there are fewer terms than the map has left, the order is kept and the gaps close.
  5. Lowest peak load.

  Level 1 and a valid plan come first. The later levels keep the best answer found within a small deterministic limit. One worker and fixed seeds make plans repeatable. A search that stalls is restarted with a second and third fixed seed, because which seed stalls differs between machines.
- **Summers** are off by default. When on, the limit for a summer term is a setting of the student (6 hours at first), not a published rule.
- **Review.** `planner/review.py` does not trust the scheduler. It audits the student's record plus the plan with the audit engine and its independent checker, and re-checks every prerequisite, season, load and duplicate. A built plan that fails is a bug and not a result. `POST /api/v1/plan/check` runs the same review on a plan the student edited.
- **Published hours that do not add up.** If a program's own blocks cannot reach its totals, or part of it is a rule we could not structure, the plan covers what it can and lists the shortfall for an advisor. An edited plan is excused in the same way only when its shortfall is proven to be the smallest possible. A shortfall that only the student's own locks cause is `infeasible`, and the locks are named.

| Outcome | Meaning |
|---|---|
| `complete` | Re-audit passes with no open items |
| `conditional` | Re-audit passes, but placeholders, unknown prerequisites or advisor items remain, and they are listed. Published hours that no set of courses can reach are listed here too, both for a new plan and for an edited one |
| `needs_changes` | Only for a plan the student edited: a conflict, or a requirement left unmet. Each is listed where it occurs |
| `infeasible` | Proven impossible within the stated horizon. An unresolved prerequisite never causes this; it makes a plan `conditional`. The response names the conflicting inputs, taken from the solver's assumption core and then reduced. |
| `search_limit` | The work limit was reached, also after picking the concentration that the student's credit goes furthest in. A plan found that way names the concentration it follows. Nothing is claimed about whether a plan exists. |

Term offerings are only known where a source states them ("fall only"); otherwise the plan says the offering is unknown. Meeting times are not checked because there is no source we may fetch.

## Prerequisite expressions

Bulletin prerequisites are prose, for example "CSCE 215, C or better in CSCE 146". They are parsed into an and/or tree with grade and concurrency flags. Text the grammar does not cover is kept as an unparsed remainder, shown to the student, and counted in the coverage report. It is never dropped.

Current-edition prerequisites are used for every catalog year, because registration enforces current prerequisites, not those of the entry year. The UI says so.

## Transcript parsing

1. Reject by size, page count and magic bytes before parsing. Parse in a subprocess with a time limit.
2. Extract words with positions using `pdfplumber`, in memory. The upload is streamed into a bounded buffer. Framework spooling to temporary files is disabled, and the parser subprocess receives bytes through a pipe.
3. A line-oriented state machine reads sections: transfer credit, institution terms, in-progress, totals.
4. Return course records only. Identity lines are discarded in step 3 and never placed in the result or in an error message.
5. Classify grades by section. A grade that is not in the known list for that section gives the record status `unresolved`: it earns nothing until the student confirms it.
6. Mark repeats twice over: whether an attempt counts in the GPA, and whether it earns credit. Credit is given once.
7. Recompute hours and GPA and compare them with the printed totals. A mismatch is reported to the student, because it means something was misread.

Definitions for the computed totals:

- **Status.** W is `withdrawn`. F, WF, FN, U, I, NR and AUD are `no_credit`.
- **Attempted hours.** Every graded USC attempt (A to F, WF, FN, S, U, SC, S+), including earlier and forgiven attempts, plus recognised transfer and exam credit. W, I, NR, AUD, in-progress and `unresolved` rows are left out.
- **GPA** is empty, not 0, when no graded hours exist. A printed 0.00 is treated as equal to empty.
- **Exam credit** is a transfer block whose heading names an exam programme such as Advanced Placement, IB, CLEP or Cambridge.

The student reviews and can correct the parsed list before the audit.

## API

| Route | Purpose |
|---|---|
| `GET /api/v1/meta` | Catalog years, with the data date, course count and programs per trust level of each |
| `GET /api/v1/programs?year=` | Summaries from the program index, `not_yet` included. Filters: `q`, `kind`, `trust` |
| `GET /api/v1/programs/{id}?year=` | Summary, full record, `attest` prompts, choices and discrepancies |
| `GET /api/v1/courses?year=` | Search by code or title. Filters: `q`, `subject`, `outcome`, `min_number`, `max_number`. Pages: `limit` up to 100, `offset` |
| `GET /api/v1/courses/{code}?year=` | One course with its printed prerequisite tree |
| `POST /api/v1/transcripts/parse` | PDF in, course records out |
| `POST /api/v1/audit` | Courses and programs in, audit out |
| `POST /api/v1/graph` | Nodes and edges for selected programs |
| `POST /api/v1/plan` | Audit inputs and preferences in, semester plan out |
| `POST /api/v1/plan/check` | An edited plan in, the same plan with its problems out |
| `GET /healthz` | Liveness and database check |

- **Program detail.** `program` is the whole catalog record, and is empty for a `not_yet` program. The UI finds the Carolina Core panel by the `component` of each top-level requirement. `attests` and `choices` repeat the prompts and `any` nodes of the tree with the `ref` to send back in `attested` and `choices`.
- **Course detail** is the catalog record plus `unparsed`, the printed text we could not structure. The same text stays in its place in the tree as an `other` item. There is no description, because we do not store them.
- **Search** runs over the cached catalog in memory, not in Postgres. A year has about 5,000 courses, and the audit needs them in memory anyway.
- **Caching.** Catalog `GET` routes send `Cache-Control: public, max-age=300`. Errors and every `POST` send `no-store`.
- **Unknown values.** An unknown year is 422 `unknown-year` on every route, an unknown program or course is 404.
- **Size limits.** The JSON `POST` routes stop reading a body at 512 KB and answer 413. Text, lists and page sizes in every request have a maximum.
- **Request limits.** Each address may send 30 transcripts, and 120 audits, plans, checks and graphs, at once. Both refill within a minute. Beyond that the answer is 429 `too-many-requests`. Audits and plans also share a fixed number of solver places. A request waits up to 10 seconds for one, with at most 31 others, and otherwise gets 503 `planner-busy`. One that leaves gives up its turn. Both answers carry `Retry-After`.

TypeScript types are generated from the OpenAPI document. CI fails if they are out of date.

## Security and privacy

- Untrusted PDFs: size and page limits, subprocess with timeout, no embedded-file or link handling.
- Validation errors on student-data routes are redacted. The framework default echoes submitted values, so it is replaced.
- The web server and any reverse proxy must not buffer request bodies to disk. The deployment guide states the setting for each supported host, and the Compose test uploads a near-limit PDF to prove it for our stack.
- Access logs record method, route template, status and duration. No bodies, query values or filenames.
- `Cache-Control: no-store` on every student-data response. Strict CSP, no third-party scripts, no analytics.
- Course search and detail are `GET` routes, so what is typed there is in a URL. They are for looking up one course. The web app must not send them a transcript's course list, and the access log leaves out paths and query values.
- Student state stays in browser memory. Closing the tab clears it.
- Per-address rate limit on every costly route (`http/limits.py`). Counts are kept in memory, per process, for at most 10,000 addresses. An address is dropped at the first limited request that comes more than a minute after its last one. Our own log never holds an address, and the image turns off uvicorn's access log, which would. A reverse proxy keeps its own log. The limits are generous because a campus network can put many students behind one address.
- `FORWARDED_HOPS` says how many entries at the end of `X-Forwarded-For` our own proxies wrote. With 0, the default, the API uses the socket address, and everyone behind the web server shares one allowance. The Next.js server passes on whatever header a client sends, so set 1 only behind a proxy that writes the header itself. A header with fewer entries than that is ignored.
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

1. **Transcript tokens for `CR` and transfer grades.** Unknown until checked against a real transcript. The known passing codes in transfer and exam sections are T, TR, CR and T-prefixed letters from TA to TC. They earn credit and stay out of the GPA. TD+, TD and TF earn nothing, because the regulations bar transfer work below 2.0 from any degree. I, W, F and U forms earn nothing. Any other token is `unresolved` until the student confirms it. A minimum-grade rule that such a grade cannot prove becomes "needs advisor review".
2. **Refresh loses work.** Allowed: a print view, a warning before leaving, and export/import of a JSON file the student saves. The file holds the catalog year, chosen programs, course records, confirmations and the plan, and no identifiers. It is a download the student starts, and the only exception to memory-only state. Nothing is written to browser storage.
3. **Where the engines run.** In FastAPI, statelessly, on course records without identifiers.
4. **Older years.** Requirements come from that year's major map. Prerequisites, course titles and Carolina Core lists come from the 2026-2027 bulletin, with a notice. A map-only program always carries a `manual` item saying the full rules for that year could not be read, so its audit can never show as complete. Minors have no maps, so older years have none. When a year has several maps for one major, the slots they share are the program and the rest is a choice of concentration. A slot such as "Cognate Course" is a `manual` item with `places`: how many courses it holds and which could fill them. The audit leaves it to an advisor. The planner keeps room for those courses, or assumes that a leftover course the student has fills the slot, and says so. `places.assume` limits that to courses which are beyond doubt: a slot named after a subject assumes nothing below the 300 level, a cognate or minor assumes nothing, because an advisor approves it as a whole, and neither does any slot with a note that the parser does not fully understand. A course that a map prints more often than it can count is required once, and the rest is an advisor item. When the terms of a map leave out more than a course of the degree's hours, as with a clinical year it only describes, those hours are an advisor item too and are never planned as free electives. The same goes for a part the map describes outside its terms.

   Three more rules keep a map as printed. "CHEM 141 & 141L" asks for both, while a lecture printed with the hours of its lab asks for the lecture and offers the lab. A note that one course may be taken in place of another becomes a `fallback` option. A course a map only suggests, as in "HIST 111 (Elective)", is named in the reason of the slot and is not required, but "Carolina Core GHS Course: HIST 111 or HIST 112" is a choice between the two. A numbered note that is nothing but a list of courses, such as "CSCE 317 or any CSCE course 500 or higher", says what fills the slots with its number. A lecture and lab printed as a pair stay that pair, whatever lab the current catalog names. A note that sets one level for every course of its slots, such as "Courses must be 300-level or above", narrows what may be planned there. A note that asks for several courses in one language becomes an advisor item of its own. Any other note is only pointed to, and the slot stays open. A slot printed with as few as 0 hours is an advisor item that says it may still be required. When slots share choices, a small solver gives each slot the courses it needs, and the slots left over are advisor items.

   In the current bulletin, a rule about students who place out of a language course ("can replace those 6 credits with 6 RUSS credits at the 300-500 level") is a `fallback` option beside the courses it names. Where the page does not list those courses one by one, it stays an advisor item.
5. **Minors and second majors in plans.** They fill free-elective slots first, then extend the plan. The solver does this through the fewest-terms objective, with no special case.
6. **CS and minor overlap.** Settled during M2 from the program pages and stored as sharing rules with sources.
7. **Credit load.** Default maximum 16, adjustable from 3 to 21 with a warning above 18. No minimum, because a final term can be light. Summers are off by default. The University sets limits by college, so the UI points to the advisor for overloads.
8. **Core effective terms.** A course counts for an outcome when it was taken in or after the effective term. Transfer and exam credit without a term is accepted with a note.

### Parsing in the browser instead of the API

Gemini's review of the fixed decisions suggested parsing PDFs in the browser so identifiers never leave the device. That is a real privacy gain. We keep server parsing for now: the brief fixes it, and one Python parser is easier to test and harden. The parser returns only `ParsedTranscript`, so it can move to the client later without touching the audit, graph or planner.

## Decisions on the UI plan's open questions

Numbers match [UI_PLAN.md, section 9](UI_PLAN.md#9-open-questions--contradictions-found). Where SPEC.md differs, this section wins.

1. **Smallest width** is 320 px.
2. **Step order** is upload, review, programs, audit, graph, planner. The header always shows the chosen year and programs, and changing them is possible from any step.
3. **"Not yet" programs** have no `Program` record. `GET /api/v1/programs` returns summaries (new model `ProgramSummary`: `id`, `kind`, `title`, `college`, `excluded_with`, `trust`, `bulletin_url`). Only a summary's `trust` can be `not_yet`, shown as "Not available". The pipeline writes one summary for every program in the bulletin index to `data/catalog/<year>/program-index.json`, and the seeder loads them into their own table. `programs` still holds full records only.
4. **Status labels.** Audit: `complete` is Met, `in_progress` is In progress, `partial` and `not_started` are Remaining (with the hours left), `needs_review` is Needs advisor review, `placeholder` is Your choice and appears only in plans. Graph: Completed, In progress, Eligible next, Eligible if you pass current courses, Blocked, Needs advisor review.
5. **Audit panels.** The UI groups nodes by `component` inside each program. Two majors can print different Carolina Core rules, so their Core panels are not merged.
6. **Editing a plan.** `POST /api/v1/plan/check` takes the plan request plus the edited terms and returns a `PlanResult` without moving anything. `PlannedItem` gains `problems: tuple[str, ...]` for the card. `PlanPreferences` gains `locked_terms`: nothing is added to, moved into or removed from those terms. `Placement` (used for locks and edits) takes either a course or a requirement node, so placeholders can be locked too. There is no minimum load.
7. **Errors and meta.** Every error body is `{"detail": {"code", "message"}}`. `GET /api/v1/meta` also returns, for each catalog year, its data date and the number of programs per trust level.
8. **CSP.** `style-src` stays without `'unsafe-inline'`. It blocks `style` attributes in served HTML, `setAttribute("style", ...)` and `<style>` tags without the nonce. It allows scripts to set `element.style` properties, which is how React updates styles in the browser. So the graph loads with `ssr: false`, and no server-rendered component uses a `style` prop. Not tested yet: an end-to-end test must fail on any CSP violation. If React Flow breaks this, add `style-src-attr 'unsafe-inline'` and keep `style-src-elem` strict.
9. **Grade codes** are defined in `domain/grades.py`. Confirmations and branch choices live on the audit step.
10. **`Cache-Control: no-store`** applies to every `POST` route, and the web server's forward route must not cache them. Catalog `GET` routes hold no student data and may be cached.

**Alternatives in the graph.** Edge groups can say "(A or C) and (B or C)", which is correct but hard to read for a rule printed as "A and B, or C". The course detail therefore formats the unflattened `Course.prerequisites` tree from `GET /api/v1/courses/{code}`.

**Privacy copy.** Do not say "sent over HTTPS": that depends on the host, and a local run uses HTTP. Say the PDF is sent to this site's server and read in memory. Say no transcript contents or personal details are saved, not "nothing is saved": the access log keeps the method, route, status and duration.
