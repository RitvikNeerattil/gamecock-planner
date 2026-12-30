# What is left

State on 2026-12-30. `main` holds M0 to M6 (catalog pipeline, transcript parser, audit engine, API, planner and the web flow from upload to semester plan) and the request limits. GitHub secret scanning and push protection are on. A scan of the history on the same day found no secrets, no real transcripts and no student data.

## M7, coverage

Done on `feat/m7-coverage` (PR 16). Gemini and GPT each reviewed it once, their findings are fixed, and GPT's check of the fixes is open:

- 209 of the 216 programs in the 2026-2027 bulletin. [COVERAGE.md](../COVERAGE.md) lists the 7 left out: six certificates, which are out of scope, and Jewish Studies Minor, whose page prints no total.
- Every major is compared with all of its major maps. The differences are in [DATA_DISCREPANCIES.md](DATA_DISCREPANCIES.md), and none of them has been resolved.
- Unit tests for the page, phrase, map, matching and comparison code.
- A Carolina Core course that a program requires by name can take part in an overlay.
- A new student in each of the 209 programs gets an audit and a plan. Geological Sciences needs summer terms, and the plan says so. Most plans take a few seconds. The slowest, English, takes about 17 on a desktop computer.

Left to do:

- Load the older catalog years from the major maps. They have one source, so they can never be `verified`.
- Semester plans per concentration, for the majors that have no general map.

No program is `verified`. That needs a person to read each rule against two sources, and the University to settle the open differences.

## Other work

- M8: end-to-end, keyboard and accessibility tests, README with screenshots, deployment guide (with `FORWARDED_HOPS` and `SOLVERS`), RESUME_NOTES.md.
- M9: the full release audit and PUBLIC_RELEASE_CHECKLIST.md with a licence recommendation. The repository is already public at the owner's request, so this audit is overdue.
