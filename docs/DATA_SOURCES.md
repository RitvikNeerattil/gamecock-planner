# Data sources and sourcing plan

Facts below were observed on 2026-12-29. Every record in `data/` carries its own source URL and retrieval date; this file explains the sources themselves.

## Official sources

| ID | Source | Used for | URL | Catalog years reachable |
|---|---|---|---|---|
| S1 | Academic Bulletin, program pages | Requirement trees, footnotes, course-sharing notes, the bulletin's own copy of the major map | `https://academicbulletins.sc.edu/undergraduate/<college>/.../<program>/` | 2026-2027 only (current edition) |
| S2 | Academic Bulletin, course descriptions | Titles, credit hours, prerequisites, corequisites, cross-listings | `https://academicbulletins.sc.edu/undergraduate/course-descriptions/<subject>/` | 2026-2027 only |
| S3 | Academic Bulletin, Carolina Core Courses | Course list per learning outcome with effective terms, overlay courses, integrative courses by major | `https://academicbulletins.sc.edu/undergraduate/carolina-core-courses/` | 2026-2027 list, each row has an effective term |
| S4 | Academic Bulletin, Undergraduate Academic Regulations | Grades, GPA, repeats, forgiveness, residency, course sharing | `https://academicbulletins.sc.edu/undergraduate/policies-regulations/undergraduate-academic-regulations/` | 2026-2027 |
| S5 | Academic Bulletin, Founding Documents Requirement | Approved course list | `https://academicbulletins.sc.edu/undergraduate/founding-document-courses/` | 2026-2027 |
| S6 | University Advising Center, Major Map Repository and Archive | Semester-by-semester official map PDFs | `https://sc.edu/about/offices_and_divisions/advising/advisor_toolbox/major_maps/` | 2019-2020 to 2026-2027 (1,453 PDFs listed) |
| S7 | College and department pages on sc.edu | Second source for minors | for example `https://sc.edu/study/colleges_schools/engineering_and_computing/academics/undergraduate_programs/undergraduate_minors/` | current only |
| S8 | Registrar, transfer credit pages | How transfer and exam credit is posted | `https://sc.edu/about/offices_and_divisions/registrar/transfer_credits/` | current only |
| S9 | Faculty Senate, Committee on Curricula and Courses reports | Approved program changes; second source for minors | for example `https://sc.edu/about/offices_and_divisions/faculty_senate/about/news/2023/candcdecreport.pdf` | by meeting date |
| S10 | Previous bulletin site (Acalog) | Program pages for older catalog years, selected programs only | `http://bulletin.sc.edu/preview_program.php` | allowed with a 120 s crawl delay, but holds only 2019-2020. Low priority |

## What we will not fetch, and what that costs

| Excluded | Why | Consequence |
|---|---|---|
| `academicbulletins.sc.edu/archives/` | Disallowed in robots.txt | For catalog years before 2026-2027 the only reachable official source is the major map. Those records are single-source and can never be marked `verified` by us. |
| `/course-search/api/`, `/search/`, `/ribbit/`, `/pdf/`, `/class-search/` | The first four are disallowed in robots.txt. We treat class search the same way because it is the same live application. | No live section times. Plans are conflict-free with respect to prerequisites, corequisites, published term restrictions, duplicate credit and credit load. They are **not** checked for meeting-time clashes. |
| Third-party pages, including uploaded copies of real transcripts | Not official, and other people's private records | The transcript layout is modelled from official documentation and the general Banner layout, using invented data. |

No official minor maps were found: the expected URL returns 404 and the map archive lists none. Minors are therefore checked against Faculty Senate curriculum reports (S9), or a college or department page where one lists courses. A page that only describes the minor in prose does not count as a second source.

## How a major is checked against its maps

The bulletin page gives the requirements. Every major map of the program is then compared with it, one map for each concentration.

- Each map is compared by itself, and a difference in some of the maps says in how many. Only a course the bulletin requires is different: it is missing when no map names it, because one concentration leaves out what another needs.
- Compared: courses that only one source names, credit hours, minimum grades, seasons, the published totals, and the bulletin's own copy of the map.
- The bulletin prints a range of hours and a map prints one plan. That is a difference only when the plan lies outside the range, or when the least hours of the degree differ.
- Many maps print a lecture with the hours of its lab, such as "CHEM 111, 4 hours". The slot is split only when the hours add up exactly and the requirements name the lab.
- Nothing is chosen silently. The audit follows the bulletin, the difference stays open in [DATA_DISCREPANCIES.md](DATA_DISCREPANCIES.md), and the program stays `ingested`.

How far a map confirms the bulletin is counted per program in [COVERAGE.md](../COVERAGE.md): courses that both name with the same minimum grade. This is evidence for a later review. It never makes a program `verified`.

## Fetching rules

- robots.txt is read and enforced by the fetcher for every host; a disallowed URL raises an error, it is not skipped silently.
- One request at a time per host, at least 1 second apart, or the host's own crawl delay if longer. `bulletin.sc.edu` asks for 120 seconds, so it is used for selected programs and never for bulk ingestion.
- Requests go out with a descriptive user agent that contains no personal contact details.
- Every response is cached on disk under `.cache/` (git-ignored) and re-used. Re-running the pipeline makes no network calls unless `--refresh` is given.

## Copyright

sc.edu states that site content is copyrighted and may not be copied or redistributed without permission. So:

- The repo stores **facts in our own structure** (course codes, credit hours, which courses satisfy which rule). It does not store PDFs, HTML, course descriptions or page prose.
- Course descriptions are linked, never reproduced.
- A short prerequisite phrase is kept only where the parser could not fully structure it, so a reader can see what was not understood.
- [PUBLIC_RELEASE_CHECKLIST.md](../PUBLIC_RELEASE_CHECKLIST.md) reminds the owner to consider asking the University for permission. The repo has been public since 2026-12-29, at the owner's request.

## Trust levels

| Status | Meaning | Shown in the UI as |
|---|---|---|
| `verified` | Every rule was read by a reviewer and is supported by at least two official sources. Every difference is logged with its evidence and is resolved. One open discrepancy, or one rule with a single source, keeps the program `ingested`. | Verified |
| `ingested` | Produced by the pipeline and passes validation, not read in depth, or only one official source exists | Automatically imported, check with your advisor |
| `not yet` | Known to exist, no usable data | Not available |

Any single rule the parser cannot structure becomes a `manual` node. The audit shows it as "Needs advisor review" and never counts it as met or unmet.

## Published rules the auditor relies on (S4)

- Within one program, a course may not count toward more than one of Carolina Core, College, Program and Major Requirements. The rule does not apply to optional components such as a minor or an additional major. Programs and minors may add stricter rules of their own.
- At most two Carolina Core overlays; Carolina Core must total at least 31 hours.
- Grade factors: A 4, B+ 3.5, B 3, C+ 2.5, C 2, D+ 1.5, D 1. F and WF earn 0 and count as attempted. S, U, AUD, T, W and I do not enter the GPA.
- Transfer work graded below 2.0 on a 4-point scale does not apply toward any degree.
- When a course is repeated both grades count in the GPA unless forgiveness was applied; credit is given once.
- The last 25% of the degree, and at least half of major and of minor course hours, must be taken at the University.
- Courses numbered 100 or below do not count toward a degree.
- A student may use the bulletin in force at first enrollment, or a later one, for eight years.
