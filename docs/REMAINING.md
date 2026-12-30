# What is left

State on 2026-12-29, when work paused. `main` holds everything up to PRs 7 (audit engine) and 12 (API and graph).

## Waiting for review

CI is green on all three. None may merge until a model other than Claude approves it. The Gemini reviews stopped on a usage limit that night, and GPT is at its spending cap.

| PR | What | Head | Needs |
|---|---|---|---|
| 13 | Web app: upload, review, audit, graph | `9a2332f` | A second look at the last commit; the rest was approved |
| 11 | Planner | `78a0b74` | Third review round; the two findings from round two are fixed |
| 14 | Web plan step, stacked on 11 | `d777e2f` | Second review; both blocking findings are fixed |

Merge 13 and 11 first, then 14.

## M7, coverage (this branch, not finished)

Done: a new parser reads bulletin program pages into requirement trees. In a survey of the 216 indexed programs it reads 99 majors and 110 minors. Six are certificates, which are out of scope, and `jewish-studies-minor` prints no total. Of the programs read, 5 majors and 33 minors need no advisor item. The requirement trees of the three programs already in the catalog come out the same as before, apart from rules that the build adds later. Ruff and strict mypy pass.

**One test fails on this branch:** `test_committed_catalogs_pass_schema_round_trip_and_determinism`. The evidence record has a new field, `advice_set_aside`, and the stored catalog has not been rebuilt yet.

Left to do:

- Pass the new reference lists into the build, build every major and minor, and keep going when one program fails. It stays `not_yet`, with the reason.
- Rebuild the catalog, then regenerate COVERAGE.md and DATA_DISCREPANCIES.md.
- Write unit tests for `pages.py`, `phrases.py`, `reference.py` and `tree.py`. They have none.
- Let an overlay name a single Core course, in `audit/solve.py`, `audit/check.py`, the exhaustive test and ARCHITECTURE.md. Core areas of 0 to N hours are now course counts, which need this.
- Make `apply_major_policies` work for programs other than Computer Science, and compare sharing rules by their whole scope when removing duplicates.
- Check every program against its major map, credit the map as a second source where it agrees, and give a reason for each trust level.
- Load the older catalog years from the major maps. They have one source, so they can never be `verified`.
- Open a pull request and have another model review it.

No program is `verified` yet. Computer Science has four open discrepancies, and each minor has a rule that only one source states.

## Other work

- Rate limit per client and a concurrency bound for the parse, audit and plan endpoints, as ARCHITECTURE.md promises.
- Bring ORCHESTRATION.md up to date after row 36: the PR 7, 10, 11, 12, 13 and 14 reviews, and the GPT and Gemini usage stops.
- CHANGELOG entries for M4 and M5, and for M6 once it merges.
- M8: end-to-end, keyboard and accessibility tests, README with screenshots, deployment guide, RESUME_NOTES.md.
- M9: the full release audit and PUBLIC_RELEASE_CHECKLIST.md with a licence recommendation. The repository is already public at the owner's request, so this audit is overdue.
