# What is left

State on 2026-12-31. `main` holds M0 to M7 (catalog pipeline, transcript parser, audit engine, API, planner, the web flow from upload to semester plan, and every program of the 2026-2027 bulletin) and the request limits. GitHub secret scanning and push protection are on. A scan of the history on the same day found no secrets, no real transcripts and no student data.

## M7, coverage

Done in PR 16, after one review by Gemini and five by GPT:

- 209 of the 216 programs in the 2026-2027 bulletin. [COVERAGE.md](../COVERAGE.md) lists the 7 left out: six certificates, which are out of scope, and Jewish Studies Minor, whose page prints no total.
- Every major is compared with all of its major maps. The differences are in [DATA_DISCREPANCIES.md](DATA_DISCREPANCIES.md), and none of them has been resolved.
- Unit tests for the page, phrase, map, matching and comparison code.
- A Carolina Core course that a program requires by name can take part in an overlay.
- A new student in each of the 209 programs gets an audit and a plan. Geological Sciences needs summer terms, and the plan says so. Most plans take a few seconds. The slowest, English, takes about 20 on a desktop computer.

Seven earlier years, 2019-2020 to 2025-2026, are read from their major maps: 85 to 96 of the 99 majors a year. They have one source, so they can never be `verified`. The rest have no map for that year or one that cannot be read, listed in each year's `skipped.json`. Minors have no maps. Known limits of these years:

- Course details come from the 2026-2027 bulletin. A course that was renumbered since can be planned under both numbers: EDML 598 and 599, now 498 and 499, make the older Middle Level Education plans too long.
- Some maps do not add up to the total they print. COVERAGE.md counts these findings for each year.
- The R.N. to B.S.N. and Cardiovascular Technology maps leave out part of the degree. The app says how many hours are missing.

A plan follows the map of the concentration a student picks, in every year. Known limits:

- A few majors, such as International Business and Marine Science, have maps for concentrations that the bulletin does not list as a choice. Those students get the general map, or none.
- An optional concentration without a map of its own follows the general map of the major.
- Some Music plans list fewer hours than the degree, because the rest are advisor items such as lessons and ensembles that repeat.

No program is `verified`. That needs a person to read each rule against two sources, and the University to settle the open differences.

## Other work

- **Three pull requests wait for a review by a model other than Claude, which wrote them.** Merge them in this order: PR 18 (older years), PR 19 (M8), PR 20 (M9). All findings so far are fixed and CI passes. The last fixes are not reviewed yet, because GPT reached its spend cap and Gemini does not start.
- Before PR 20 is merged: repeat the scans in PUBLIC_RELEASE_CHECKLIST.md and update its totals.
- M8 is written and waits for a review: README with screenshots, [DEPLOYMENT.md](DEPLOYMENT.md), [ACCESSIBILITY.md](ACCESSIBILITY.md), RESUME_NOTES.md, and a fix for the focus in the graph drawing. Not done: a check with a real screen reader, and a run of the proxy examples on a real server.
- M9 is written and waits for a review: [PUBLIC_RELEASE_CHECKLIST.md](../PUBLIC_RELEASE_CHECKLIST.md). It found no secrets and no student data. It leaves six decisions to the owner, among them the license and the owner's email address in the commit history.
- Pillow has a known vulnerability without a fix (CVE-2026-137940). The app does not use the affected part. Update it when a fix is out.
