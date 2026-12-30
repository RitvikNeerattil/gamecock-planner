# Gamecock Planner — Product & Engineering Specification

Status: Draft (M0)  
Scope: University of South Carolina (Columbia) undergraduate degree audit, prerequisite visualization, and conflict-free semester planning.  
Authoritative source constraints: [docs/DATA_SOURCES.md](DATA_SOURCES.md).

---

## 1. Problem and Users

### 1.1 Problem
UofSC Columbia undergraduates need a single, fast way to answer three questions using their Self Service Carolina (SSC) unofficial transcript PDF:
1. Which requirements for my major(s), minor(s), and Carolina Core remain?
2. Which remaining courses unlock which downstream courses?
3. What conflict-free semester-by-semester plan gets me to graduation?

Official portals do not combine interactive prerequisite exploration with editable multi-semester what-if planning, and students should not need to create accounts or entrust personal academic records to a third-party database.

### 1.2 Users
- **Primary — UofSC Columbia Undergraduates**: Full-time, part-time, transfer, AP/IB/exam-credit, double-major, and minor-seeking students evaluating degree progress or planning future terms across catalog years.
- **Secondary — Academic Advisors (Indirect)**: Review printed or screen-shared audit and plan summaries brought by students. Advisors remain the sole authority for official degree clearance.

---

## 2. Goals and Explicit Non-Goals

### 2.1 Goals
- **Zero-persistence student privacy**: Parse SSC unofficial transcript PDFs strictly in server memory, strip all PII before returning data, and hold student state exclusively in browser memory.
- **Accurate, transparent requirement auditing**: Model Carolina Core, Founding Documents, college/program/major, and minor requirements as a generic tree with catalog-year versioning, published UofSC academic rules (S4), trust badges, and explicit `Needs advisor review` markers for unstructured rules.
- **Interactive prerequisite exploration**: Render an interactive prerequisite/corequisite graph paired with a synchronized, keyboard-accessible non-visual equivalent.
- **Conflict-free semester planning**: Generate and validate semester plans against prerequisites, corequisites, published term restrictions, duplicate/cross-listed credit, and credit-hour limits, following the official major map (S6) when available.
- **First vertical slice**: Deliver full end-to-end support for **Computer Science (B.S.C.S.)**, **Data Science minor**, **Cybersecurity Operations minor**, Carolina Core (S3), and Founding Documents (S5).

### 2.2 Explicit Non-Goals
- **No live section or meeting-time clash checking**: `/course-search/api/`, `/search/`, `/ribbit/`, `/pdf/`, and `/class-search/` are excluded per [DATA_SOURCES.md](DATA_SOURCES.md). Plans never check seat counts, instructors, or time-of-day overlaps, and the UI must state this explicitly.
- **No user accounts or student database**: Postgres stores catalog and provenance data only. No login, saved profiles, or server-side student history.
- **No official degree-clearance guarantee**: Every audit displays a "verify with your advisor" disclaimer; the tool does not replace DegreeWorks or Banner.
- **No graduate, non-Columbia campus, or pre-2026-2027 archive scraping**: `academicbulletins.sc.edu/archives/` is disallowed in `robots.txt`; pre-2026-2027 catalog years rely solely on archived major maps (S6) and cannot reach `verified` status.
- **No copyrighted prose redistribution**: Never store or display full sc.edu HTML, PDFs, or course description prose; link to official pages instead.

---

## 3. User Stories

- **US-1 (Transcript upload & privacy)**: As an undergraduate, I want to upload my SSC unofficial transcript PDF without creating an account and see my courses extracted with my name, ID, birth date, and address stripped so I can plan without risking my privacy.
- **US-2 (Manual entry & correction)**: As a student with pending grade updates, unmapped transfer/AP credits, or no PDF handy, I want to enter, edit, or delete courses and grades in the browser so my audit reflects my true record.
- **US-3 (Degree audit)**: As a Computer Science B.S.C.S. student adding a Data Science or Cybersecurity Operations minor, I want to see which requirements are met, in progress, remaining, or flagged for advisor review, along with GPA, overlap, and residency checks.
- **US-4 (Catalog-year selection)**: As a continuing student, I want to pick my bulletin catalog year (within the 8-year rule) and see how requirements and data trust levels change across years.
- **US-5 (Prerequisite graph)**: As a student planning upper-division coursework, I want to inspect an interactive dependency graph (and an accessible table view) showing which courses are unlocked by my completed and in-progress work.
- **US-6 (Conflict-free semester plan)**: As a student mapping out graduation, I want a conflict-free semester plan aligned with the official major map that I can customize while checking prerequisites, corequisites, term restrictions, duplicates, and credit load.

---

## 4. Screen-by-Screen Main Flow and States

### 4.1 Global Shell & Persistent Chrome
- **Header**: App title, active catalog year and selected programs summary, primary navigation (`Upload & Setup`, `Transcript`, `Audit`, `Graph`, `Planner`), and a **Reset session** button (with confirmation) that clears all browser-memory student state and returns to Screen 1.
- **Persistent Audit / Planning Chrome**: "Verify with your advisor" disclaimer, catalog **Data last updated** date (ISO date from catalog provenance), and official source links for active programs.
- **Live Sync**: Any course edit on `Transcript` or program/year change immediately re-evaluates `Audit`, `Graph`, and `Planner` conflict checks in browser memory.

### 4.2 Screen 1 — Upload & Program Setup
- **Primary flow**: User selects catalog year, primary major, and optional additional major(s)/minor(s), then uploads an SSC unofficial transcript PDF or chooses **Start without transcript (manual entry)**. Successful PDF upload advances to Screen 2 (`Transcript`).
- **Controls**: Drag-and-drop / file picker (`application/pdf`), "Start without transcript" button, catalog year dropdown, primary major selector, optional additional major(s) and minor(s) multi-selects, and a concise privacy notice summarizing in-memory parsing and zero persistence.
- **Trust preview**: Program selectors display trust badges (`Verified`, `Automatically imported, check with your advisor`, `Not available`).
- **Empty / Initial**: No courses loaded; upload and manual entry CTAs are both enabled.
- **Loading**: Upload progress indicator and `aria-live="polite"` status ("Parsing transcript in memory and stripping personal identifiers...").
- **Error**: Actionable inline alerts for non-PDF files, oversized files, password-protected PDFs, scanned image PDFs, non-SSC documents, or API unavailability, each offering retry or manual entry.

### 4.3 Screen 2 — Transcript Review & Manual Course Entry
- **Primary flow**: User reviews parsed completed, in-progress, and transfer/AP rows, resolves flagged warnings (unknown courses, unmapped AP credits, `I` grades), adds or corrects courses, and proceeds to `Audit`.
- **Layout**: Summary strip (parsed cumulative GPA when present, computed GPA, earned credit hours, in-progress hours, and a "Personal identifiers stripped" confirmation notice) above an editable, filterable course table grouped by `Completed`, `In Progress`, and `Transfer / Exam`.
- **Manual entry & correction**: Inline row edit/delete controls and an "Add course" form accepting subject, number, title (auto-filled when catalog-matched), credit hours, term, grade (`A`–`WF`, `S`, `U`, `AUD`, `T`, `W`, `I`, `CR`, transfer grade codes), source (`UofSC`, `Transfer`, `AP/Exam`), and flags (`Repeat`, `Grade Forgiveness`). Unknown catalog codes, unmapped AP credits, `I` grades, and `<=100`-level courses show non-blocking row warnings and optional manual catalog-course mapping.
- **Empty**: Shown when starting manually; displays an empty course table, primary "Add course" CTA, and secondary "Upload PDF instead" link.
- **Loading**: Inline lookup spinner while matching typed course codes against catalog metadata.
- **Error**: Field-level validation messages (invalid credits, malformed subject/number, unrecognized grade code) preventing invalid row commits.

### 4.4 Screen 3 — Degree Audit
- **Primary flow**: User inspects remaining requirements across Carolina Core, Major(s), and Minor(s), checks GPA/residency/overlap outcomes, and navigates to `Graph` or `Planner` to sequence remaining courses.
- **Layout**: Top summary cards (overall completion ratio excluding `manual` nodes, cumulative/major/minor GPAs, residency checks, active trust badge, count of `Needs advisor review` items) followed by collapsible requirement-tree panels for **Carolina Core** (including overlays & Founding Documents), **Major(s)**, and **Minor(s)**.
- **Node presentation**: Every node displays title, status icon + text (`Met`, `In Progress`, `Remaining`, `Needs advisor review`), matched courses, remaining hours/count, grade/GPA thresholds, and official source link. Selecting a remaining course opens a detail popover/drawer with credits, structured prerequisites, and an external bulletin link.
- **Empty**: If no major is selected, prompts selection; if a selected program has status `Not available`, renders an explicit coverage notice with the official bulletin link; if 0 courses are entered, displays 0% met and all structured rules as `Remaining`.
- **Loading**: Tree skeleton placeholders while audit computation runs.
- **Error**: Non-silent section error alert with retry control if catalog data fails to load.

### 4.5 Screen 4 — Prerequisite Graph
- **Primary flow**: User explores which remaining courses are eligible next vs. blocked, traces prerequisite chains, or switches to the synchronized table view.
- **Layout**: View switcher offering **(a) Interactive Graph** (DAG of courses for selected programs + Carolina Core, zoom/pan, filters for `All`, `Eligible Next`, `Remaining`, `By Program`, and node detail drawer showing prerequisites, corequisites, published term restrictions, and downstream unlocked courses) and **(b) Accessible Table View** (synchronized non-visual equivalent).
- **Empty**: Prompts user to select at least one program if none is chosen; if all program courses are completed, shows a completion banner with toggle to inspect the full completed DAG.
- **Loading**: Layout calculation indicator while positioning graph nodes.
- **Error**: Automatic fallback to Accessible Table View with a banner notice if SVG/Canvas rendering fails.

### 4.6 Screen 5 — Semester Planner
- **Primary flow**: User generates a conflict-free plan from remaining courses, optionally locks terms or placements, moves/adds/removes courses, and verifies zero structural conflicts remain.
- **Layout**: Prominent banner: *"Plans check prerequisites, corequisites, published term restrictions, duplicate/cross-listed credit, and credit load. Meeting-time clashes and live seat availability are NOT checked."* Controls for "Generate / Regenerate Plan", starting term, maximum credits per term, Summer-term inclusion toggle, and per-term/per-course lock toggles. Main board displays chronological semester columns with course cards, credit totals, and per-card/per-term conflict badges.
- **Empty**: When no remaining structured courses exist or no major is selected, explains why no plan is generated and links to Setup or Audit.
- **Loading**: Solver progress indicator during plan generation.
- **Error / Infeasible Constraints**: Displays exact blocking reasons (e.g., locked course conflicts with prerequisite, credit cap too low for corequisite pair) and highlights affected cards without crashing.

---

## 5. Functional Requirements

### 5.1 Transcript Parsing and Manual Entry
- **FR-1 (PDF Upload & Format Validation)**: The API shall accept PDF files up to a configurable limit (default 10 MB), verify `%PDF-` magic bytes, and reject non-PDF, password-protected/encrypted, scanned image-only (near-zero extractable text), and non-SSC/Banner documents with distinct HTTP 400/422 error codes.
  - *Acceptance criteria*:
    - Uploading a renamed non-PDF returns an explicit invalid-file-type error and zero rows.
    - Uploading an encrypted PDF or image-only scanned PDF returns distinct error codes advising unlocked PDF upload or manual entry.
    - Uploading an unrelated text PDF returns a non-SSC format-mismatch error before row parsing.
- **FR-2 (Course, Grade & Transfer Extraction)**: Modelled from official Banner/SSC documentation (never third-party real transcripts), the parser shall extract terms, subject codes, course numbers, credit hours, grades (`A`, `B+`, `B`, `C+`, `C`, `D+`, `D`, `F`, `WF`, `S`, `U`, `AUD`, `T`, `W`, `I`, `CR`, and transfer grade codes), in-progress enrollments, and transfer/AP credit blocks.
  - *Acceptance criteria*:
    - Synthetic SSC fixtures covering completed, in-progress, transfer (`T`/`CR`/transfer grade codes), and AP/exam blocks parse with 100% row, credit, and grade accuracy.
- **FR-3 (GPA & Credit Summary)**: The application shall compute attempted hours, earned hours, quality points, and cumulative/program GPAs from parsed and manually edited courses, surfacing any mismatch against the transcript's printed GPA as an informational note.
  - *Acceptance criteria*:
    - Computed GPA matches hand-calculated S4 grade-factor fixtures to two decimal places across mixed letter, `WF`, and non-GPA grades.
- **FR-4 (PII Stripping)**: Before returning any parser response, the server shall discard student name, student ID, date of birth, and address; the API response schema shall define zero PII fields.
  - *Acceptance criteria*:
    - Pydantic schema tests confirm zero PII fields in response models.
    - Integration tests assert zero occurrences of synthetic fixture PII strings (name, ID, DOB, address) in serialized JSON output.
- **FR-5 (Manual Entry, Correction & Mapping)**: Users shall be able to add, edit, and delete courses in browser memory, toggle `Repeat` and `Grade Forgiveness` flags, and map unmapped AP or unknown courses to catalog courses.
  - *Acceptance criteria*:
    - Every CRUD or flag update synchronously refreshes transcript totals, audit status, graph eligibility, and planner remaining courses in memory.

### 5.2 Degree Audit Engine
- **FR-6 (Generic Requirement Tree)**: The auditor shall evaluate recursive requirement trees built from `all-of`, `any-N-of`, `credit-hours` (backed by explicit list or subject/level filter), `course`, and `manual` nodes, supporting grade minimums and GPA minimums.
  - *Acceptance criteria*:
    - Unit tests verify all five node types and nested combinations.
    - Courses below a node's minimum grade (e.g., `D` when `C` is required) are rejected for that node; GPA minimums fail when qualifying subset GPA is below threshold.
- **FR-7 (`Manual` Node Semantics)**: Any rule the ingestion pipeline cannot structure shall become a `manual` node (retaining at most a short unresolved prerequisite/rule phrase, never full prose), display **"Needs advisor review"**, and never count toward met or unmet progress totals.
  - *Acceptance criteria*:
    - `manual` nodes display "Needs advisor review" in the UI and are excluded from both numerator and denominator of met/unmet credit and rule counts.
- **FR-8 (Published UofSC Academic Rules — S4)**: The auditor shall enforce:
  - Grade factors: `A=4`, `B+=3.5`, `B=3`, `C+=2.5`, `C=2`, `D+=1.5`, `D=1`, `F=0` (attempted), `WF=0` (attempted); `S`, `U`, `AUD`, `T`, `W`, `I`, and `CR` excluded from GPA.
  - Repeats & forgiveness: repeated courses include both grades in GPA unless forgiveness is flagged; credit is awarded once.
  - Course-level floor: courses numbered `100` or below never count toward degree credit.
  - Intra-program overlap ban: within one program, a course may not count toward more than one of Carolina Core, College, Program, and Major Requirements; optional components (minors, additional majors) may share courses unless program/minor rules forbid it.
  - Carolina Core rules: minimum 31 hours, maximum two overlay courses, and S3 effective-term eligibility.
  - Residency checks: total institutional share (`>= 25%`, flagging late-transfer last-25% verification for advisor review), `>= 50%` of major hours at UofSC, and `>= 50%` of minor hours at UofSC.
  - *Acceptance criteria*:
    - Isolated rule tests pass for intra-program double-counting rejection, major/minor sharing, `WF` GPA impact, repeat credit deduplication, `<=100` exclusion, 31-hour / 2-overlay Carolina Core limits, and residency thresholds.
- **FR-9 (Catalog-Year Versioning)**: Users shall select a catalog year; the auditor evaluates against that version and displays an 8-year bulletin validity note. Pre-2026-2027 years derived solely from S6 major maps are marked `Automatically imported, check with your advisor`.
  - *Acceptance criteria*:
    - Switching catalog years re-evaluates the audit tree and updates trust badges cleanly.
- **FR-10 (First Vertical Slice Coverage)**: The vertical slice shall include complete structured trees for **Computer Science (B.S.C.S.)**, **Data Science minor**, **Cybersecurity Operations minor**, **Carolina Core**, and **Founding Documents** for 2026-2027 (plus reachable S6 major map years for CS B.S.C.S.).
  - *Acceptance criteria*:
    - Integration tests verify end-to-end audits for synthetic CS B.S.C.S. profiles paired with each minor.

### 5.3 Prerequisite Graph
- **FR-11 (DAG Construction & Node States)**: The graph engine shall construct a directed graph from catalog prerequisite and corequisite relationships for active programs and classify every node as `Completed`, `In Progress`, `Eligible Next`, `Blocked`, or `Needs advisor review`.
  - *Acceptance criteria*:
    - Node classifications match transcript state and structured prerequisite/corequisite rules across unit tests.
- **FR-12 (Graph Filtering, Highlighting & Links)**: Users shall be able to filter by status or program, highlight transitive prerequisites and unlocked courses for any selected course, and open the official external course description link.
  - *Acceptance criteria*:
    - Selecting any course highlights its ancestor prerequisites and descendant dependents accurately and provides an external official link without reproducing course prose.
- **FR-13 (Accessible Non-Visual Equivalent)**: All graph data, filters, status classifications, prerequisites, corequisites, and unlocked courses shall be operable in a synchronized keyboard-accessible table/tree view.
  - *Acceptance criteria*:
    - Keyboard-only navigation tests confirm full feature parity in the table view without touching the visual graph canvas.

### 5.4 Semester Planner
- **FR-14 (Major-Map-Guided Plan Generation)**: Given remaining requirements and user term settings, the planner shall generate a conflict-free semester sequence prioritizing official S6 major map term orderings when available, while interleaving remaining Carolina Core, minor, and additional major courses.
  - *Acceptance criteria*:
    - For a baseline CS B.S.C.S. profile, the generated plan preserves major-map ordering with zero prerequisite, corequisite, term-restriction, duplicate, or credit-load violations.
- **FR-15 (Real-Time Conflict Validation)**: Every generated or user-modified plan shall validate each course and term against: (1) prerequisites, using the shared evaluator in ARCHITECTURE.md (an in-progress course counts for later terms, or the same term where concurrent enrollment is allowed, and is conditional on its grade), (2) corequisites in the same or prior term, (3) published term restrictions, (4) duplicate or cross-listed credit, and (5) the configured maximum credit load per term. There is no minimum: a light final term is valid.
  - *Acceptance criteria*:
    - Introducing any of the five violations via plan edit surfaces a specific, labelled conflict badge on the affected course or term.
- **FR-16 (Interactive Editing, Locking & Scope Disclaimer)**: Users shall be able to move, add, or remove courses across terms, toggle Summer terms, lock specific placements before regeneration, and see the persistent notice that meeting-time clashes are not checked.
  - *Acceptance criteria*:
    - Regeneration retains all locked placements verbatim and either resolves unlocked courses around them or reports exact constraint conflicts.

### 5.5 Data, Trust Levels, and Provenance
- **FR-17 (Catalog-Only Postgres Storage & Copyright Compliance)**: Postgres shall hold only structured catalog facts (programs, catalog years, requirement trees, courses, credit hours, prerequisite/corequisite ASTs, cross-listings, Carolina Core mappings, major map sequences, and provenance: source URL, retrieval date, trust status). No copyrighted HTML, PDFs, page prose, or full course descriptions shall be stored.
  - *Acceptance criteria*:
    - Database schema checks verify zero student/PII tables and zero full-description prose columns; every catalog entity references a source URL and retrieval date.
- **FR-18 (Trust Levels & Disclaimers)**: The UI shall display trust badges (`Verified`, `Automatically imported, check with your advisor`, `Not available`), catalog `Data last updated` date, source links, and the "Verify with your advisor" disclaimer on every audit view.
  - *Acceptance criteria*:
    - Component tests verify accurate rendering of all three trust labels, disclaimer text, update date, and source URLs.
- **FR-19 (Graceful Degradation)**: Programs marked `Not available` or minors sourced only from prose (marked `Automatically imported, check with your advisor`) shall degrade gracefully without crashing the audit, graph, or planner.
  - *Acceptance criteria*:
    - Selecting a `Not available` or `ingested`-only program displays the appropriate trust notice and keeps remaining available sections functional.

---

## 6. Privacy and Security Requirements

- **PS-1 (In-Memory PDF Parsing)**: Uploaded PDFs shall be processed strictly from memory buffers (`BytesIO`); the backend shall never write uploaded files to disk, temp directories, caches, or databases.
- **PS-2 (Zero PII Return or Logging)**: The parser shall drop student name, student ID, date of birth, and address prior to response serialization, and application/access logs shall never record uploaded file payloads, extracted text lines, or PII.
- **PS-3 (Browser-Memory-Only Student State)**: The only exception is a JSON file the student chooses to download, which holds the catalog year, programs, course records, confirmations and plan, and no identifiers. Parsed courses, manual edits, and semester plans shall live exclusively in React/browser memory and must never be written to `localStorage`, `sessionStorage`, IndexedDB, cookies, or server storage.
- **PS-4 (No Accounts or Tracking)**: No user accounts, login tokens, or third-party analytics/telemetry scripts receiving academic data shall exist.
- **PS-5 (Parser Resource & Input Hardening)**: The upload endpoint shall enforce max body size (10 MB), verify `%PDF-` magic bytes and `application/pdf` media type, enforce parse timeouts (e.g., 5 s) and page/object limits against PDF bombs, and sanitize all error outputs.
- **PS-6 (Transport & Header Security)**: Production deployments shall require HTTPS/TLS (protecting in-transit transcript PDFs), restrict CORS to the web app origin, and set a strict Content Security Policy (CSP).

---

## 7. Accessibility and Responsive Design Requirements

- **A11Y-1 (WCAG 2.2 AA Compliance)**: All views shall conform to WCAG 2.2 Level AA: complete keyboard navigation, visible focus rings, logical heading hierarchy and ARIA landmarks, explicit form labels/error associations, and `aria-live` announcements for async parse and validation updates.
- **A11Y-2 (No Colour-Only Status)**: Every status badge (`Met`, `In Progress`, `Remaining`, `Needs advisor review`, trust levels, planner conflicts, graph states) shall pair color with text and an icon or shape indicator, maintaining `>= 4.5:1` text contrast and `>= 3:1` UI component contrast.
- **A11Y-3 (Graph Non-Visual Equivalent)**: The prerequisite graph shall maintain a synchronized, keyboard-navigable table/tree alternative exposing course status, prerequisites, corequisites, and unlocked courses, plus `aria-label` summaries on visual nodes.
- **A11Y-4 (Keyboard Planner Controls)**: Every draggable course card in the semester planner shall include a keyboard-accessible "Move to term" action menu.
- **RESP-1 (320 px Upward Responsiveness)**: All screens shall render cleanly from `320 px` viewport width upward without unintended horizontal page scrolling. Narrow viewports (`< 768 px`) shall stack split panels and convert multi-column term boards into scrollable rails or accordion stacks while meeting WCAG 2.2 AA minimum target sizes (`>= 24x24 CSS px`; `>= 44x44 CSS px` preferred on primary controls).

---

## 8. Performance Targets

*Note: All metrics below are **design targets**, not measured benchmarks.*

| Operation | Target (p95) | Notes |
|---|---|---|
| SSC PDF parse + PII strip (`<= 10 pages`) | `< 1.5 s` | In-memory FastAPI parse |
| Degree audit evaluation (major + minor + Core) | `< 150 ms` | Rule evaluation against indexed catalog tree |
| Prerequisite graph layout & paint (`<= 150 nodes`) | `< 250 ms` | Interactive SVG/Canvas + synced table |
| Conflict-free semester plan generation | `< 5 s` | First target was 500 ms and is not met: on a development laptop a new CS student takes about 1.3 s, a typical student 1.6 s, and the longest plans (12 terms) up to 7 s. We kept the slower design because it proves that no shorter plan exists |
| Initial page shell load | `< 2.0 s` | Next.js SSR/static shell + catalog metadata |

---

## 9. Edge Cases

| Case | Expected Behavior | User-Facing Output |
|---|---|---|
| **Repeats** | Both grades enter GPA unless forgiveness is flagged; credit hours awarded once (S4). | Transcript marks duplicate attempt; audit counts credit once. |
| **Grade forgiveness** | Forgiven attempt excluded from GPA calculation per S4; record stays visible. | Row shows `Forgiven` tag; GPA updates immediately. |
| **Withdrawals (`W`)** | Excluded from GPA; `0` earned credits. | Listed in transcript; never satisfies requirements. |
| **`WF` grade** | Enters GPA as `0.0` and counts as attempted hours (S4); `0` degree credit. | Reflected in GPA drop; requirement stays unmet. |
| **Incomplete (`I`)** | Excluded from GPA and earned hours; not counted as `In Progress` credit. | Warning badge prompts user to update once resolved. |
| **Pass-fail / Non-GPA (`S`, `U`, `AUD`, `T`, `CR`, transfer codes)** | Excluded from GPA (S4). `S`, `T`, `TR`, `CR` and `TA` to `TC` earn eligible hours; `TD+`, `TD` and `TF` earn `0`; `U`, `AUD` earn `0`. An unrecognised code earns nothing until the student confirms it. | Credit counted where allowed; GPA unaffected. |
| **AP credit without direct equivalent** | Never silently satisfies named-course rules; stays unmapped or general elective if `>100` level. | Highlighted for manual catalog mapping or advisor review. |
| **Unknown courses** | Retained in transcript state; excluded from automated named-course satisfaction. | "Unknown catalog course" warning + manual mapping control. |
| **Cross-listed courses** | Equivalent cross-listed codes satisfy requirements/prereqs (S2); physical attempt counted once. | Audit shows cross-listed match; planner blocks duplicate. |
| **Double majors** | Intra-program overlap ban does not block sharing across two majors unless program rules restrict it (S4). | Both majors audited; any shared-credit rules applied. |
| **Switching catalog year** | Re-evaluates audit, prereqs, and planner under selected year; checks 8-year rule context. | Banner warns if pre-2026-2027 year drops to `ingested` map-only data. |
| **Scanned image PDF** | Zero/near-zero text layer detected; parse aborted cleanly. | Error asks for text-based SSC PDF or manual entry. |
| **Password-protected PDF** | Encryption detected on open; rejected immediately with zero logging. | Error prompts unlocked PDF upload or manual entry. |
| **Wrong document** | Non-PDF or PDF lacking Banner/SSC transcript markers rejected before row parsing. | Format-mismatch error; no partial garbage rows imported. |

---

## 10. Open Questions

Answered in [ARCHITECTURE.md](ARCHITECTURE.md#answers-to-the-specs-open-questions).

1. **Exact SSC transcript tokens for `CR`, transfer grade codes, and forgiveness**: Because real transcripts are excluded ([DATA_SOURCES.md](DATA_SOURCES.md)), exact Banner/SSC line formatting for `CR`, transfer grade codes, and repeat/forgiveness markers must be verified against official Registrar/Banner documentation (S8).
2. **Ephemeral memory vs. local PII-free export/import**: Since browser memory clears on refresh, should we provide a local PII-free JSON export/import and print-friendly advising sheet, plus a `beforeunload` warning?
3. **Audit/graph/planner execution boundary**: Should rule evaluation and planning execute in FastAPI (receiving stripped course JSON statelessly per request) or in TypeScript in the browser (fetching catalog JSON from FastAPI)?
4. **Pre-2026-2027 catalog year fallback**: Because `academicbulletins.sc.edu/archives/` is disallowed, pre-2026-2027 years only have S6 major maps. Should older catalog years inherit 2026-2027 course prerequisite metadata with an `ingested` warning, or disable full prerequisite/minor auditing for those years?
5. **Minor & double-major interleaving with major maps**: Because no official minor maps exist (S6), should the planner automatically place minor courses into open/free elective slots on the major map before appending extra semesters?
6. **CS B.S.C.S. + Data Science / Cybersecurity Operations overlap rules**: Confirm exact course-sharing limits between the B.S.C.S. major, college requirements, and both minors from S1 and S7 during vertical-slice ingestion.
7. **Default credit-load and summer defaults**: Confirm default Fall/Spring min/max credit bounds (e.g., 12–18) and whether Summer terms are opt-in only.
8. **Carolina Core effective-term matching**: Confirm whether S3 effective terms are checked against the student's catalog year, the term the course was completed, or the student-favorable option per UofSC policy.
