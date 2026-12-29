# Gamecock Planner — UI, Accessibility & End-to-End Test Plan

Status: Draft (M5 Planning)  
Target stack: Next.js 16 + React 19 + TypeScript (`apps/web`), `@xyflow/react` 13, Playwright + `@axe-core/playwright`.

---

## 1. Screen Flow & State Matrix

Global shell (`apps/web/app/home-shell.tsx`): Skip link (`#main-content`), unofficial app banner, 6-step progress navigation (`1. Upload` -> `2. Review` -> `3. Programs` -> `4. Audit` -> `5. Graph` -> `6. Planner`), secondary **Export JSON** / **Import JSON** / **Print** controls, and **Reset session** (opens confirmation dialog, clears React memory, returns to Step 1). Persistent footer on Steps 3–6 displays `data_updated_at` (ISO `YYYY-MM-DD`), `disclaimer` ("Verify with your advisor"), and `ProgramAudit.sources` links.

### Step 1: Upload (or Start Manually / Import JSON)
- **Content**: Privacy summary (see §3), PDF dropzone (`<= 10 MB`, `application/pdf`), **Start without transcript**, **Import saved JSON**.
- **Controls**: `<input type="file" accept="application/pdf">`, drag-and-drop region, manual-entry button, JSON import file input.
- **States**:
  - *Empty*: Zero records loaded; all three entry CTAs enabled.
  - *Loading*: Disabled dropzone, indeterminate progress bar, `aria-live="polite"` ("Parsing transcript in memory and stripping personal identifiers...").
  - *Error*: `role="alert"` inline banner mapped from `POST /api/v1/transcripts/parse` HTTP 400/422/503 (`detail.code`: `not-a-pdf`, `too-large`, `encrypted`, `image-only`, `not-a-transcript`, `timed-out`, `invalid-pdf`, or `503` busy) with Retry and **Enter manually** actions.
  - *Partial*: Parsed succeeded with `ParsedTranscript.issues` (`severity: warning|info`) or `totals_match === false` -> auto-advances to Step 2 with top summary banner.
- **API fields**: `POST /api/v1/transcripts/parse` -> `ParsedTranscript` (`records`, `printed`, `computed`, `totals_match`, `issues`).

### Step 2: Review Parsed Record
- **Content**: Strip comparing `computed` vs `printed` totals (`attempted`, `earned`, `gpa_hours`, `quality_points`, `gpa`) + "Personal identifiers stripped" notice; grouped editable table (`Completed`, `In Progress`, `Transfer / Exam`, `Withdrawn / No Credit / Unresolved`).
- **Controls**: Inline row edit (code, title lookup via `GET /api/v1/courses`, hours, grade, term, origin, `excluded_from_gpa`, `superseded`), Delete row, **Add course** form, **Confirm unresolved grade** control, **Continue to Programs**.
- **States**:
  - *Empty*: Zero `records`; shows empty-table prompt with **Add course** and **Upload PDF instead**.
  - *Loading*: Inline spinner while querying `GET /api/v1/courses?q=...` for code/title autocomplete.
  - *Error*: Field-level `aria-describedby` validation errors (invalid hours, malformed term `Spring|Summer|Fall YYYY`, invalid grade) blocking commit.
  - *Partial*: Rows with `status === "unresolved"`, `totals_match === false`, `ParseIssue` warnings, or unmapped `1XX`/`2XX` transfer codes show icon+text row flags and non-blocking guidance.
- **API fields**: `ParsedTranscript.records` (`CourseRecord`), `printed`, `computed`, `totals_match`, `issues`; `GET /api/v1/courses`.

### Step 3: Choose Catalog Year, Majors & Minors
- **Content**: Catalog year selector (with 8-year bulletin note and pre-2026-2027 map-only notice), Primary Major selector, Additional Major(s) & Minor(s) multi-select (respecting `Program.excluded_with` and `AuditRequest.program_ids` max 6), program trust preview, and interactive `AttestNode` / `AnyNode` choice prompts if already audited.
- **Controls**: Year `<select>`, searchable program comboboxes/checkboxes, **Run Degree Audit** CTA.
- **States**:
  - *Empty*: No program selected; primary CTA disabled with hint "Select at least one major to run an audit."
  - *Loading*: Skeleton options while fetching `GET /api/v1/meta` and `GET /api/v1/programs?year=...`.
  - *Error*: 503/network alert ("Catalog unavailable") with Retry; incompatible `excluded_with` selection blocked inline with explanation.
  - *Partial*: Pre-2026-2027 or single-source `ingested` programs show `Automatically imported, check with your advisor` badge; unavailable programs show `Not available` with bulletin link.
- **API fields**: `GET /api/v1/meta` (`catalog_years`, data dates), `GET /api/v1/programs` (`id`, `kind`, `title`, `college`, `trust`, `excluded_with`).

### Step 4: Degree Audit
- **Content**: Top summary cards per `ProgramAudit` (status, overall progress excluding `manual` nodes, `hours[]`, `gpa[]`, `overlays_used`, `review_count`, trust badge, `sources[]`), `AuditResult.unused` elective/unused courses, `AuditResult.warnings`, and collapsible requirement trees grouped by `AuditNode.component` (`carolina_core` + Founding Documents, `college`/`program`, `major`, `minor`, `elective`, and `component === null` prerequisites).
- **Controls**: Tree expand/collapse (`aria-expanded`), **Attest** checkboxes (`AuditRequest.attested`), **Branch choice** radio/select on `AnyNode` concentrations (`AuditRequest.choices`), course detail drawer (`GET /api/v1/courses/{code}` link to bulletin), **Explore Prerequisite Graph**, **Build Semester Plan**.
- **States**:
  - *Empty*: 0 `records` -> 0% met, all structured nodes `not_started`; if `program_ids` empty, link back to Step 3.
  - *Loading*: Requirement tree skeletons while `POST /api/v1/audit` runs.
  - *Error*: HTTP 422/503 `role="alert"` (e.g., `SearchLimit` 503 or unknown program) with Retry / Back to Programs.
  - *Partial*: `manual` nodes (`status === "needs_review"`), `review_count > 0`, late-transfer last-25% residency advisor note, `used_fallback === true`, or `AuditNode.status === "placeholder"`.
- **API fields**: `POST /api/v1/audit` (`AuditRequest` -> `AuditResult`, `ProgramAudit`, `AuditNode`, `AppliedCourse`, `GpaResult`, `HoursResult`).

### Step 5: Prerequisite Graph
- **Content**: Mode switch (`Interactive Graph` vs `Accessible List & Table`), filter bar (`All`, `Available Next`, `In Progress`, `Conditional`, `Locked`, `Needs Review`, `Required Only`), `@xyflow/react` 13 DAG or synchronized list/table, and side/bottom Node Detail drawer (credits, grouped AND/OR prerequisites, corequisites, `unparsed` phrases, external bulletin `Course.url`).
- **Controls**: Mode toggle (`aria-pressed`), status/required filter chips, course search input, zoom/fit controls (`+`, `-`, `Fit`, `44x44 px`), list-view inspect buttons.
- **States**:
  - *Empty*: No programs selected (links to Step 3) or filter yields 0 courses ("No courses match filters" + Clear Filters button).
  - *Loading*: Layout indicator while `POST /api/v1/graph` fetches and Dagre/layered layout computes coordinates.
  - *Error*: API 422/503 alert with Retry; if WebGL/SVG/React Flow throws (ErrorBoundary), auto-switches to Accessible List View with non-blocking notice.
  - *Partial*: Nodes with `unparsed.length > 0` or `status === "needs_review"` show advisor-review badge and display raw unparsed condition snippet.
- **API fields**: `POST /api/v1/graph` (`GraphRequest` -> `PrereqGraph`: `GraphNode[]`, `GraphEdge[]`), `GET /api/v1/courses/{code}`.

### Step 6: Semester Planner
- **Content**: Persistent scope banner ("No live section or meeting-time data..."), Plan Outcome summary (`complete`, `conditional`, `infeasible`, `search_limit`), `open_items`, `warnings`, and chronological `PlannedTerm` columns containing `PlannedItem` cards.
- **Controls**: `start_term` select, `max_hours` stepper (`3..21`, inline warning above `18`), `include_summers` toggle, `max_terms` (`1..18`), **Generate / Regenerate Plan**, per-card **Lock/Unlock** (`PlanRequest.locked`), **Move to term** menu, **Add course/placeholder**, **Remove**.
- **States**:
  - *Empty*: All requirements `complete` ("No remaining courses to schedule") or missing program selection.
  - *Loading*: Disabled controls + `aria-live="polite"` ("Solving conflict-free schedule...").
  - *Error*: `outcome === "infeasible"` lists `PlanResult.blockers` in `role="alert"` and flags conflicting locked cards; `search_limit` explains work limit reached; HTTP 422/503 shows retry.
  - *Partial*: `outcome === "conditional"` lists `open_items` (placeholders `course === null`, `offering === "unknown"`, `prerequisites === "conditional"|"unresolved"`, advisor items).
- **API fields**: `POST /api/v1/plan` (`PlanRequest`: `audit`, `preferences`, `locked` -> `PlanResult`: `outcome`, `terms`, `blockers`, `open_items`, `warnings`, `checks_meeting_times`, `data_updated_at`, `disclaimer`).

---

## 2. Trust, Status, Substitutions & Provenance Signalling

Never signal status by colour alone: every badge pairs **icon + short text + distinct border/tint**.

| Signal / Field | Visual Presentation (Icon + Text) | Behaviour & Placement |
|---|---|---|
| `trust === "verified"` | Check-shield icon + `Verified` | Shown in Step 3 picker & Step 4 card header with `sources[]` links. |
| `trust === "ingested"` | Info-circle icon + `Automatically imported, check with your advisor` | Shown in Step 3 & Step 4 (`trust_note` shown in expandable tooltip/detail). |
| `trust === "not yet"` *(planned)* | Slash-circle icon + `Not available` | Disables audit selection; renders official bulletin link. |
| `RecordStatus === "unresolved"` | Warning-triangle icon + `Unresolved grade — earns 0 hrs until confirmed` | Step 2 row badge + inline grade-confirmation dropdown (`usc`/`transfer`/`exam` codes) or mark `withdrawn`/`no_credit`. |
| `AuditNode.type === "manual"` / `needs_review` | User-check icon + `Needs advisor review` | Excluded from met/unmet credit totals; counted in `review_count`. |
| `AuditNode.type === "attest"` | Checkbox + `Student confirmation required` | Renders `prompt`; checked state appends `'program-id/node-id'` to `AuditRequest.attested`. |
| Sharing & `AnyNode` choices | Radio group + `Program choice` tag; `Shared` / `Co-satisfies (0 extra hrs)` pills | `AnyNode` branch picker writes `AuditRequest.choices`; `AppliedCourse.counts_for_hours === false` displays `"Reused — adds 0 extra hours"`. |
| `AuditNode.used_fallback === true` | Swap-arrows icon + `Published substitution used` | Highlights node and prompts student to confirm substitution with advisor. |
| Provenance & Disclaimer | Calendar icon + `Catalog data updated YYYY-MM-DD`; Banner: `Verify with your advisor` | Persistent footer on Steps 3–6 from `data_updated_at` and `disclaimer`. |

---

## 3. Privacy Copy (Matched to Actual Architecture)

Copy must never claim client-side PDF parsing or zero network transmission; it must state the exact boundary from `docs/ARCHITECTURE.md`:

- **Step 1 Upload Notice**: *"Your transcript PDF is sent to this site's server and read in memory only. Your name, student ID, birth date, and address are discarded before results return. No transcript contents or personal details are saved to disk, logs, or a database."*
- **Persistent Session Notice (Header / Step 2)**: *"Your course list, selections, and semester plan stay only in this browser tab's memory (never localStorage or cookies). Reloading or closing the tab erases everything."*
- **Export / Import JSON Dialog**: *"Download a JSON copy of your catalog year, programs, course records, confirmations, and plan (no personal identifiers). Once saved, that file is stored on your device under your control."*
- **Before-Unload Prompt**: Trigger native `beforeunload` warning whenever `records.length > 0` or `locked.length > 0`.

---

## 4. Prerequisite Graph (`@xyflow/react` 13)

- **Node Meaning**: Each `GraphNode` renders a custom React Flow node showing `code`, truncated `title`, `hours` range, `required` tag (`Required` vs `Elective/Optional`), and one of 6 status indicators (icon + text + border style):
  - `complete` (Check + solid border), `in_progress` (Clock + dashed border), `available` (Play/Unlock + double/accent border), `conditional` (Hourglass + dotted border), `locked` (Lock + muted border), `needs_review` (Alert + amber dashed border).
- **Edge & AND/OR Group Meaning**:
  - `kind === "prerequisite"`: solid directed edge with arrowhead; label shows `min_grade` (e.g. `C+`) and `concurrent` tag if allowed.
  - `kind === "corequisite"`: dashed edge with `Coreq` badge.
  - **AND/OR Grouping**: For a given `target`, edges sharing the same `GraphEdge.group` value are **OR alternatives**; distinct `group` values on `target` are **AND requirements**. When a target has multiple groups or >= 2 edges in one group, render lightweight edge pill labels (`OR: Group 1`, `OR: Group 2`) and list the structured boolean expression (`(A or B) AND C`) in the Node Detail drawer. Selecting a node highlights all transitive ancestors and downstream unlocked courses (`dimmed` class on unrelated nodes).
- **Phone (`< 768 px`) Behaviour**: Default to **Accessible List & Table View** on initial load below `768 px` so 320 px users get zero cramped panning. Provide a segmented switch to open the bounded-height (`60vh`, max `420 px`) React Flow canvas with touch pan/pinch and `44x44 px` `+`, `-`, and `Fit` buttons.
- **Synchronized Keyboard & Screen-Reader List View**:
  - Shares the exact filter state, selected node, and detail drawer as the graph.
  - Grouped by `GraphNode.depth` tiers (or sortable table columns: `Course`, `Hours`, `Required`, `Status`, `Prerequisites (AND/OR)`, `Corequisites`, `Unlocks`).
  - Arrow keys / `Tab` navigate rows; `Enter`/`Space` on a course selects it, highlights its upstream/downstream chains in the list, and moves focus or updates the Node Detail drawer with `aria-live="polite"`.

---

## 5. Semester Planner

- **Term Columns**: Desktop (`>= 768 px`) renders chronological `PlannedTerm` columns (`term`, `hours` total, credit-cap badge) in a horizontal board container (`overflow-x: auto`); mobile (`< 768 px`) stacks terms vertically as expandable cards (`<details>` / disclosure buttons) so the page never scrolls horizontally at `320 px`.
- **Keyboard & Pointer Move/Lock**:
  - *Pointer*: Drag-and-drop `PlannedItem` cards between terms or click card action buttons.
  - *Keyboard*: Every card exposes focusable controls (`>= 44x44 px` touch target or padded row action): **Lock in term** toggle (`aria-pressed`, adds `{course, term}` to `PlanRequest.locked`), **Move to term** `<select>` (lists existing terms + `New term`), and **Remove**.
- **Conflict Explanation**:
  - `outcome === "infeasible"` renders `PlanResult.blockers` in a top `role="alert"` panel and marks conflicting locked cards with an error badge (`Conflict`) + reason.
  - Card-level states surface `prerequisites === "conditional"|"unresolved"|"unmet"`, `offering === "unknown"` (`"Term offering unknown — check schedule"`), and `open_items` / `warnings` (e.g., overload `> 18` credits) with plain-language remediation ("Unlock or move after CSCE 146").
- **No Live Section Data Banner**: Non-dismissible banner above the board: *"Meeting-time clashes, instructors, and open seats are NOT checked (live class search is not available). Verify times in Self Service Carolina before registering."* (`checks_meeting_times === false`).

---

## 6. WCAG 2.2 AA Testable Requirements

1. **Focus order & step transitions**: Tab order follows visual DOM order; advancing or switching steps updates `document.title` (`"<Step> — Gamecock Planner"`) and moves focus to `#main-content` or the active step's `<h1>`.
2. **Live regions**: Async operations (`POST /transcripts/parse`, `/audit`, `/graph`, `/plan`) announce start and completion via a single `aria-live="polite"` status region; validation/API errors and infeasible-plan blockers use `role="alert"`.
3. **Target size (2.5.8)**: All interactive controls are `>= 24x24 CSS px`; primary buttons, step tabs, checkboxes, graph zoom controls, and planner Move/Lock buttons are `>= 44x44 CSS px` with `>= 8 px` spacing.
4. **Reflow at 320 px (1.4.10)**: Zero document-level horizontal scrolling (`document.documentElement.scrollWidth <= 320`) at `320 px` viewport width and `400%` zoom; wide transcript tables and desktop planner boards scroll only inside labelled container regions (`tabindex="0"`, `role="region"`).
5. **Reduced motion (2.3.3)**: Under `@media (prefers-reduced-motion: reduce)`, disable CSS transitions, skeleton shimmer, smooth scrolling, and React Flow `fitView({ duration: 0 })`.
6. **Contrast (1.4.3, 1.4.11)**: Normal text `>= 4.5:1`, large text (`>= 18 pt` / `14 pt bold`) and UI borders/icons/focus rings (`3 px` `#11608B` light / `#6BC4F5` dark) `>= 3.0:1`.
7. **Headings & landmarks**: Exactly one `<header>`, `<nav aria-label="Steps">`, `<main id="main-content" tabIndex={-1}>`, and `<footer>`; one `<h1>` per step, sequential `<h2>`–`<h3>` without skipped levels.
8. **Error identification & prevention (3.3.1, 3.3.3, 3.3.4)**: Invalid form fields set `aria-invalid="true"` + `aria-describedby` pointing to plain-language fix instructions; `Reset session` requires explicit confirmation.

---

## 7. Visual Direction & Verified Colour Tokens

**Identity**: Independent, editorial academic utility—clean warm stone paper and deep garnet accent inherited from `apps/web/app/globals.css`, paired with `system-ui, sans-serif` body copy (`16 px` base, `1.5` line-height, `4/8 px` spacing scale, `tabular-nums` for credits/GPAs) and `ui-monospace` for course codes (`CSCE 146`). Must **not** display any UofSC logo, seal, Gamecock mascot, or official site header/footer chrome.

| Token | Light Hex | Pair Tested | Light Contrast | Dark Hex | Dark Contrast (on `bg`/`surface`/badge) |
|---|---|---|---|---|---|
| `bg` / `text` | `#FAF8F7` / `#221B1D` | `text` on `bg` | **15.96:1** | `#161213` / `#F6F1F3` | **16.63:1** (`#F6F1F3` on `#161213`) |
| `surface` / `text` | `#FFFFFF` / `#221B1D` | `text` on `surface` | **16.90:1** | `#211B1D` / `#F6F1F3` | **15.17:1** (`#F6F1F3` on `#211B1D`) |
| `text-muted` | `#5C5054` | on `surface` / `bg` | **7.69:1** / **7.26:1** | `#C7B8BD` | **8.89:1** / **9.75:1** |
| `accent` / `on-accent` | `#62162D` / `#FFFFFF` | `on-accent` on `accent` | **12.56:1** | `#E07A96` / `#1A0B10` | **6.73:1** (`#1A0B10` on `#E07A96`) |
| `accent` on `surface` | `#62162D` / `#FFFFFF` | link / outline btn | **12.56:1** | `#E07A96` / `#211B1D` | **5.97:1** (`#E07A96` on `#211B1D`) |
| `border` (UI >= 3:1) | `#8C7A80` | on `surface` | **4.03:1** | `#9B8990` | **5.14:1** (`#9B8990` on `#211B1D`) |
| `focus` (UI >= 3:1) | `#11608B` | on `bg` | **6.46:1** | `#6BC4F5` | **9.59:1** (`#6BC4F5` on `#161213`) |
| `ok` (`Met`/`Verified`) | `#155734` on `#EAF6EE` | badge text / bg | **7.74:1** | `#6EE09B` on `#132E1E` | **8.90:1** |
| `prog` (`In Progress`) | `#0D4F73` on `#E8F3FA` | badge text / bg | **7.82:1** | `#7BC8F6` on `#122938` | **8.17:1** |
| `warn` (`Advisor Review`) | `#7A4300` on `#FDF3E3` | badge text / bg | **7.26:1** | `#F4B860` on `#33220D` | **8.63:1** |
| `err` (`Blocked`/`Error`) | `#9E1C28` on `#FCECEF` | badge text / bg | **6.94:1** | `#FF8D97` on `#3B151A` | **7.27:1** |

*(Computed via WCAG 2.x relative luminance `L` formula `(max(L1,L2)+0.05)/(min(L1,L2)+0.05)`. Dark mode header `#4B1022` with `#F6F1F3` text measures **13.46:1**.)*

---

## 8. End-to-End Test Plan (Playwright + Axe)

Generate PDFs in test setup from synthetic fixtures in `apps/api/tests/fixtures/transcripts/` (on `origin/feat/m3-transcripts`) using `tools.transcripts.generate.draw`—never real transcripts.

1. **Happy path (Upload -> Audit -> Graph -> Plan)**:
   - *Fixture*: `01_plain_student.json` rendered to synthetic PDF; program `computer-science-bscs` + `data-science-minor` (`2026-2027`).
   - *Steps & Assertions*: Upload PDF -> verify PII strings absent from DOM/network response -> Step 2 shows computed `2.45` GPA & `28.0` earned hours -> Step 3 selects year/major/minor -> Step 4 renders `ProgramAudit` cards, `Automatically imported, check with your advisor` badge, `data_updated_at`, and `Verify with your advisor` -> Step 5 switches to List View, filters `Available Next`, selects a course and reads unlocked dependents -> Step 6 generates plan, asserts meeting-times disclaimer visible and `checks_meeting_times` honoured.
2. **Unresolved grade, totals mismatch & manual correction**:
   - *Fixtures*: `05_transfer_unrecognised_grade.json` (`ART 101` grade `EX`) and `13_printed_gpa_mismatch.json`.
   - *Steps & Assertions*: Upload `05` -> Step 2 flags `ART 101` as `Unresolved grade` (`0` earned hours) -> resolve grade to `TC` -> verify earned hours update synchronously (`7.0` -> `10.0`). Upload `13` -> verify mismatch warning banner (`totals_match: false`) appears.
3. **Upload error rejection & manual-only entry**:
   - *Fixture*: `14_not_a_transcript_bank_letter.json` rendered to PDF, plus non-PDF bytes.
   - *Steps & Assertions*: Upload -> assert `role="alert"` error message (`not-a-transcript` / `not-a-pdf`) with zero imported rows -> click **Start without transcript** -> add `CSCE 145` (`A`, `4` hrs) manually -> run Audit and verify `CSCE 145` satisfied and `CSCE 146` unlocked in Graph.
4. **JSON Export / Import & Session Reset**:
   - *Fixture*: `02_ap_credit_cr.json`.
   - *Steps & Assertions*: Upload -> export JSON -> assert file contains `records` and zero PII strings -> click **Reset session** and confirm -> verify state cleared -> import exported JSON -> verify `records` and selected programs restored; verify `localStorage.length === 0` and `sessionStorage.length === 0`.
5. **Planner keyboard lock, move & infeasible conflict**:
   - *Fixture*: Manual entry or `01_plain_student.json`.
   - *Steps & Assertions*: On Step 6 using keyboard only (`Tab`, `Enter`, `Select`), lock a course requiring `CSCE 146` into Term 1 while `CSCE 146` is locked into Term 2 -> Regenerate -> assert `outcome === "infeasible"` `role="alert"` displays `blockers` -> unlock and regenerate -> verify `complete` or `conditional`.

- **Automated Accessibility**: Run `@axe-core/playwright` (`withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])`) on every step (1–6) at `1280x800` and `320x640`, in both `light` and `dark` `colorScheme`, asserting zero violations and `document.documentElement.scrollWidth <= window.innerWidth`.
- **Manual Pass Checklist**: Screen reader walkthrough (NVDA/VoiceOver) of Step 4 requirement tree, Step 5 Graph List View AND/OR groups, and Step 6 Move-to-term menu; 200% browser text zoom; `prefers-reduced-motion: reduce`; visual focus-ring check on dark and light themes; keyboard-only tab order audit.

---

## 9. Open Questions & Contradictions Found

1. **Minimum viewport width (`320 px` vs `360 px`)**: `docs/SPEC.md:186` (`RESP-1`) and `docs/MILESTONES.md:18` specify `360 px`, whereas WCAG 2.2 AA 1.4.10 Reflow requires `320 CSS px`. Plan targets `320 px` to satisfy both.
2. **Screen order (`Upload -> Review -> Programs` vs `Programs + Upload` on Screen 1)**: `docs/SPEC.md:50-54` places catalog year and program selection on Screen 1 alongside PDF upload, whereas this plan uses `Upload -> Review -> Programs -> Audit -> Graph -> Plan`. Switching order or keeping a persistent program summary requires confirming the preferred default entry UX.
3. **`"not yet"` trust level missing from domain models**: `docs/SPEC.md:56,80,159` and `docs/DATA_SOURCES.md:51-55` define `not yet` (`"Not available"`), but `apps/api/gamecock/domain/catalog.py:20` restricts `Trust = Literal["verified", "ingested"]`, and `Program` (`catalog.py:140,147`) requires non-empty `requirements` and `sources`. API/domain cannot currently serialize `"not yet"` programs.
4. **`AuditStatus` and `GraphNode.status` label mismatches**: `docs/ARCHITECTURE.md:89` omits `"placeholder"`, while `apps/api/gamecock/domain/results.py:15-17` includes it and `docs/SPEC.md:78` lists only four labels (`Met`, `In Progress`, `Remaining`, `Needs advisor review`, collapsing `partial` and `not_started`). Similarly, `GraphNode.status` (`results.py:89`) defines `"available"`, `"conditional"`, `"locked"` whereas `docs/SPEC.md:131` names `Eligible Next` and `Blocked` without `conditional`.
5. **Audit panel grouping (`Carolina Core` vs per-program `requirements`)**: `docs/SPEC.md:76-77` specifies separate panels for Carolina Core, Major(s), and Minor(s), but `AuditResult` (`results.py:76-83`) groups all `AuditNode`s inside each `ProgramAudit.requirements` (`results.py:66`) tagged by `component`. UI must extract `component === "carolina_core"` across majors or render per-program.
6. **Planner interactive edit validation & locks**: `docs/SPEC.md:97,147-152` specifies per-term locks, moving/adding/removing cards with per-card conflict badges, and min/max defaults (`12–18` in `SPEC.md:243` vs `3–21` with no minimum in `ARCHITECTURE.md:219` and `student.py:71`). However, `PlanRequest` (`student.py:76-85`) only supports `LockedPlacement(course: CourseCode, term)` (no per-term lock and no placeholder lock), `PlannedItem` (`results.py:111-122`) has no per-card conflict array beyond `offering` and `prerequisites`, and `ARCHITECTURE.md:157-167` defines no stateless `/api/v1/plan/validate` route for post-edit checking without re-solving.
7. **`GET /api/v1/meta` and `ErrorDetail` schema gaps**: `docs/ARCHITECTURE.md:160` states `/api/v1/meta` returns catalog years, data dates, and coverage summary, but `apps/api/gamecock/http/app.py:25-26` and `apps/web/src/api/schema.ts:59-63` only expose `catalog_years`. Also `app.py:29-30` defines `ErrorDetail.detail: str`, whereas `origin/feat/m3-transcripts` (`transcripts.py`) raises `HTTPException` with `detail: {"code": ..., "message": ...}`.
8. **CSP `style-src` vs `@xyflow/react` 13 inline style attributes**: `apps/web/proxy.ts:10` sets `style-src 'self' 'nonce-${nonce}'` with no `'unsafe-inline'` or `style-src-attr`. Because `@xyflow/react` 13 applies inline `style="..."` transforms on node/viewport elements, either `style-src-attr 'unsafe-inline'` is needed in `proxy.ts` or node positioning must be verified against strict CSP in a real browser.
9. **Grade codes and `attest`/`choices` undocumented in `SPEC.md`**: `apps/api/gamecock/domain/grades.py:14-35` handles `FN`, `NR`, `UN`, `SC`, `S+`, `TR`, and `TC+` (not listed in `SPEC.md:69`), and `AuditRequest` (`student.py:59-66`) defines `attested` and `choices` with no corresponding screen spec in `SPEC.md`.
10. **Strict `Cache-Control: no-store` scope**: `docs/ARCHITECTURE.md:176` specifies `no-store` on every student-data response; `apps/api/gamecock/http/middleware.py:34-35` applies it to all `POST` responses, which matches current student-data routes (`parse`, `audit`, `graph`, `plan`).
