# Independent Audit Test Fixtures (2026-2027)

Hand-worked expected degree-audit outcomes for University of South Carolina (Columbia) 2026-2027 programs: `computer-science-bscs`, `data-science-minor`, and `cybersecurity-operations-minor`. Every expectation is derived directly from the published Bulletin pages, Major Map, Carolina Core list, Founding Documents list, and domain models (`apps/api/gamecock/domain/*.py`) without consulting the audit engine implementation.

## File Format

Each `*.json` file contains four top-level keys:

- `description`: Short summary of the scenario being tested.
- `request`: Valid `gamecock.domain.student.AuditRequest` JSON (`year: "2026-2027"`, `program_ids`, synthetic `records`, `attested`, `choices`).
- `expected`: Implementation-independent expected audit results keyed by `program_id` and official page section titles (`"1. Carolina Core"`, `"2. College Requirements"`, `"3. Program Requirements"`, `"4. Major Requirements"`, `"Founding Documents Requirement"`, `"Prerequisites"`, `"Minor Requirements"`, `"Degree Requirements"`), with no internal node IDs:
  - `degree_hours`: `earned`, `in_progress`, `required`
  - `institutional_gpa` and per-program `program_gpa`: rounded to 3 decimal places (`null` when no graded USC attempts are in scope)
  - Per-section `status`, `met_hours`, `in_progress_hours`, and `remaining_hours` (either a number or `{"min": ..., "max": ...}` when GFL `0-6` or standard vs. concentration hours remain open)
  - `residency`: USC in-residence hours vs. required thresholds and whether the last-25% advisor check applies
  - `excluded_records`, `shared_courses`, `advisor_items`, and `invariant_notes` where multiple valid course assignments exist
- `reasoning`: Step-by-step justification naming the published page for each rule applied.

> **Note on `attested` and `choices`:** `AuditRequest.attested` and `AuditRequest.choices` take internal `'program-id/node-id'` identifiers. Because these fixtures are independent of internal node IDs, `request.attested` and `request.choices` are left as `[]`. Test runners should bind the catalog's GFL placement `AttestNode` ID for case 13 (`assumes_gfl_placement_attested: true`) and concentration `choices` for cases 10–11 if not inferred automatically; `invariant_notes` documents what holds without `choices` too.

## Cases

- `01_new_student.json`: Brand-new CS B.S.C.S. student with zero records (`null` GPAs, 0/120 hours, only 0-hour College Requirements complete).
- `02_mid_degree_in_progress.json`: Mid-degree CS student with 47 earned hours and 16 in-progress hours across Core, Program Requirements, and Founding Documents.
- `03_finished_120_hours.json`: Finished CS student graduating at exactly 120 hours (41 Core via `SPAN 109`/`110`, 49 Program, 30 Major, `HIST 111` co-satisfying Founding Documents).
- `04_missing_only_founding_documents.json`: Student at 120 hours with all named CS sections complete, missing only Founding Documents because GHS used `HIST 112` instead of `HIST 111`.
- `05_d_in_course_needing_c.json`: `D` grades in `ENGL 102` and `CSCE 146` (which require `C` or higher) versus `D` in `MATH 241` (passing grade only).
- `06_ap_transfer_residency_fail.json`: AP/transfer-heavy student at 120 hours with all course requirements met who fails the 30-hour (25%) USC residency rule (only 27 USC hours), plus an excluded `TD` transfer course.
- `07_repeat_without_forgiveness.json`: Repeated `CSCE 240` (`D` then `B`) without grade forgiveness: credit awarded once, both attempts in institutional and program GPAs.
- `08_repeat_with_forgiveness.json`: Repeated `CSCE 240` (`D` then `B`) with grade forgiveness: credit awarded once, forgiven `D` excluded from both institutional and MCEC program GPAs.
- `09_cs_with_ds_minor_sharing.json`: CS B.S.C.S. + Data Science minor where sharing bans block `CSCE 145`/`146` and force 3 of 4 `CSCE 5xx` courses into CS Major Electives, leaving DS Minor at 15/18 hours while allowing `STAT 509`, `MATH 344`, and `MATH 374` to share.
- `10_ai_concentration.json`: CS B.S.C.S. completing the 12-hour Artificial Intelligence concentration (`CSCE 580` + 3 AI electives) with 4 hours of free electives for 120 hours.
- `11_cybersecurity_concentration.json`: CS B.S.C.S. completing the 12-hour Cybersecurity concentration (`CSCE 201`, `522`, `548`, `557`) with 4 hours of free electives for 120 hours.
- `12_core_overlay_and_effective_term.json`: `ENGL 102` as a CMW+INF Core overlay (counted once for 3 Core hours, 1 overlay used) plus `PHIL 230` taken before its Spring 2027 Core effective term.
- `13_gfl_by_placement.json`: GFL satisfied by placement (0 Core GFL hours -> 35 Core hours and 55 Program hours with 13 Electives for 120 hours), contrasting with case 03.
- `14_cybersecurity_operations_minor_only.json`: Standalone `cybersecurity-operations-minor` audit (no CS major) using cross-listed `CSCE 104`, transfer `ITEC 293`, in-progress `ITEC 493`, and remaining `ITEC 540`.
- `15_courses_100_or_below.json`: Remedial courses numbered 100 or below (`MATH 100`, `ENGL 100`, `CSCE 099`) earning 0 degree hours while USC letter-graded `MATH 100` still enters institutional GPA.

## Ambiguous Published Rules and Readings Considered

1. **CS B.S.C.S. + Data Science Minor Course Sharing (`cs.html`, `cec.html`, `dsmin.html`)**
   - `dsmin.html` states: *"No course may be applied to both the Data Science Minor and the Carolina Core, a Major Requirement, or an additional minor."*
   - **Reading A (used here):** Under `cec.html` (*"The major requirements of a degree program are defined in category 4 of the program of study"*) and `cs.html` Program Notes (*"No Carolina Core, Lower Division Computing, Computer Science Major, or Computer Science Elective course may be counted toward a minor or application area. All other degree-required courses and electives may be used for a minor as appropriate"*), Category 3 Foundational Courses (`STAT 509`, `MATH 344`, `MATH 374`) are *not* Category 4 Major Requirements and *may* share with the Data Science minor, while `CSCE 145`/`146` (Lower Division Computing), Category 4 Major Courses, and `CSCE 5xx` applied to Major Electives may not. `MATH 141` is listed under DS Minor **Prerequisites** (outside the 18-19 minor hours), so sharing it as a prerequisite does not double-count minor hours.
   - **Reading B:** Interpreting "a Major Requirement" in `dsmin.html` colloquially to mean any course required anywhere in the CS curriculum would also block `STAT 509`, `MATH 344`, and `MATH 374`.

2. **CS Bulletin vs. Major Map `C`-Minimum Discrepancies (`cs.html` vs. `cs2026.pdf`)**
   - `cs2026.pdf` marks `Min. Grade = C` on `MATH 374` and on Semester 2's `Carolina Core SCI` slot (while leaving Semester 3's `Carolina Core SCI` blank). `cs.html` attaches footnote `1` (*"Must be passed with a grade of C or higher"*) only to `CMW`, `ARP`, `CSCE 390`, `Lower Division Computing`, and `Major Requirements`—not to `MATH 374` or `CC-SCI`.
   - **Reading A:** The Bulletin (`cs.html`) is authoritative for degree minimums (`D` passes `MATH 374` and `CC-SCI`), while the Major Map reflects recommended progression.
   - **Reading B:** Treat `MATH 374` and one `CC-SCI` course as requiring `C`. (Case 05 avoids `D` in `MATH 374` or `CC-SCI` and tests `ENGL 102` and `CSCE 146`, where both sources require `C`.)

3. **Grade Forgiveness in Program GPA (`ugreg.html` vs. `cec.html`)**
   - `ugreg.html` states generally that *"Program or progression grade point averages are not affected by this policy"* unless the program specifies otherwise, whereas `cec.html` explicitly states: *"The Program GPA computation will include all repeated grades, with the exception of those for which the university approved grade forgiveness has been applied."* Case 08 follows `cec.html` and excludes the forgiven attempt from both institutional and MCEC program GPAs.

4. **Extra `CSCE 500+` Courses in Program GPA (`cs.html` vs. `catalog.py`)**
   - `cs.html` includes *"all Lower Division Computing, Computer Science Major, and Computer Science Elective courses, and CSCE 390"* in CS Program GPA.
   - **Reading A (used in case 09):** Following `GpaRule.node_ids` in `catalog.py` (*"those the nodes name, plus those applied to them"*), only the 9 hours applied to Major Electives enter Program GPA (`53` hours total -> `3.679`).
   - **Reading B:** Include every non-500 `CSCE 500+` attempt on the transcript (`56` hours -> `3.696`).

5. **50% Major Residency Scope (`ugreg.html` vs. `cec.html`)**
   - **Reading A (used here):** "Major courses" means Category 4 `4. Major Requirements` (`15` of `30` hours, or `16.5` of `33`), matching `cec.html`.
   - **Reading B:** Include Category 3 `Lower Division Computing` (22 hours) alongside Category 4 (`52` total hours).

6. **Foreign Language `121` in `FREN`/`GERM`/`LATN`/`SPAN` (`cs.html` vs. `cc.html`)**
   - `cc.html` lists `FREN 121`, `GERM 121`, `LATN 121`, and `SPAN 121` as `GFL` courses, while `cs.html` and `cs2026.pdf` require *"the 109 and 110 courses in FREN, GERM, LATN, or SPAN or completion of the 121 course in another foreign language."* Fixtures using courses use `109` + `110` (`SPAN`, `FREN`, `GERM`) to avoid ambiguity.

7. **Remedial Courses (`<= 100`) in Institutional GPA (`ugreg.html`)**
   - `ugreg.html` bars courses numbered `100` or below from meeting any degree requirement, while defining Institutional GPA over all letter-graded USC hours attempted (excluding Pass-Fail/audit/W/I/NR). Case 15 treats letter-graded USC `MATH 100` as earning `0` degree hours while still entering institutional GPA; an alternative reading that excludes non-degree remedial hours from GPA is noted.

8. **Cybersecurity Operations Minor Grade Minimum (`cyber.html` vs. `dsmin.html`)**
   - Unlike `dsmin.html` (which explicitly requires `C` or higher on all minor courses), `cyber.html` states no `C` minimum, so a `D` passes USC courses in the minor under `ugreg.html` (while transfer courses still require `>= 2.0`).
