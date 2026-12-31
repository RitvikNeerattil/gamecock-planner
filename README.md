# Gamecock Planner

A web app for undergraduates at the University of South Carolina (Columbia). Upload your unofficial transcript and see what your degree still needs, which courses open up others, and a plan for the semesters you have left.

> This is an unofficial student project. The University does not run, review or endorse it. Always check the result with your academic advisor.

![The audit of an invented student in Computer Science](docs/images/laptop-audit.png)

## What it does

1. **Reads your transcript.** Completed and in-progress courses, grades, GPA, and transfer and exam credit. You check and correct the list before it is used, or type it in yourself.
2. **Audits your degree.** Your majors, minors and the Carolina Core, with the rules for minimum grades, overlaps, repeats and residency. A rule we cannot read with certainty is shown as a question for your advisor and never guessed.
3. **Draws the prerequisites** as a graph and as a table with the same information.
4. **Plans your semesters.** The plan respects prerequisites, the seasons courses are offered in and your course load, and follows the official major map where one exists. You can move, swap and lock courses, and the app checks the plan again.

| Prerequisite graph | Semester plan | On a phone |
|---|---|---|
| ![The prerequisite graph with one course selected](docs/images/laptop-graph.png) | ![Semesters of a plan with their courses](docs/images/laptop-plan.png) | ![The audit on a phone](docs/images/phone-audit.png) |

Every screenshot shows an invented student.

## What it covers

| Catalog year | Programs | Source |
|---|---|---|
| 2026-2027 | 209 of 216 majors and minors | The Academic Bulletin, compared with the major maps |
| 2019-2020 to 2025-2026 | 85 to 96 majors a year, no minors | The major map of that year only |

[COVERAGE.md](COVERAGE.md) lists every program. All of them are marked `ingested`. None is marked `verified`, because that needs a person to confirm each rule against two official sources, and the sources still disagree in places. The 213 open differences are in [docs/DATA_DISCREPANCIES.md](docs/DATA_DISCREPANCIES.md).

It does not know class times or open seats, so a plan can hold two classes that meet at the same time.

## How it works

```mermaid
flowchart LR
  subgraph Offline["Offline, run by a maintainer"]
    SRC["Bulletin pages and major maps"] --> PIPE["Pipeline: fetch, parse, compare"]
    PIPE --> JSON["data/catalog, one folder a year"]
    JSON --> CHECK["Validation, COVERAGE.md, differences"]
  end
  subgraph Online["Online"]
    WEB["Next.js web app<br/>student data in memory"] <--> API["FastAPI<br/>parse, audit, graph, plan"]
    JSON --> DB[("Postgres<br/>catalog only")] --> API
  end
  PDF["Transcript PDF"] --> WEB
```

- **Requirements are data.** Each program is a tree of a few node types, such as "all of", "any two of" and "9 hours from this list". The audit and the planner contain no program or course names.
- **One solver model.** The audit assigns courses to requirements with OR-Tools CP-SAT, and the planner extends the same model with terms. Every plan is audited again from scratch before it is shown.
- **The API keeps nothing.** There is no student table, no upload folder and no log of request bodies.

[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) has the details and [docs/SPEC.md](docs/SPEC.md) the specification.

## Run it

With Docker:

```sh
git clone https://github.com/RitvikNeerattil/gamecock-planner.git
cd gamecock-planner
docker compose up --build
```

Open http://localhost:3000. The catalog is in the repository, so the first start fills the database by itself. To try the app without a transcript of your own, upload [demo/invented-transcript.pdf](demo/invented-transcript.pdf) and choose Computer Science, B.S.C.S.

Without Docker you need Python 3.14 and Node 24. Create a virtual environment and start the API on the catalog files:

```sh
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e "apps/api[dev]"
python -m uvicorn tools.dev_api:app --port 8000 --no-access-log --no-proxy-headers
```

Then start the web app in a second terminal:

```sh
cd apps/web
npm ci
npm run dev
```

Open http://127.0.0.1:3000. Both servers listen on your own computer only.

To put it on a server, see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Tests

```sh
(cd apps/api && pytest tests ../../tools)     # API, audit, planner, transcripts
pip install -e "pipeline[dev]" && (cd pipeline && pytest)   # catalog pipeline and data
(cd apps/web && npm test)                     # web units
(cd apps/web && npm run build && npx playwright install chromium && npm run test:e2e)
python -m pipeline validate                   # schemas, dangling courses, cycles, totals
```

GitHub Actions runs all of these on every pull request, along with linting, type checks and the browser tests against the Compose stack. [docs/ACCESSIBILITY.md](docs/ACCESSIBILITY.md) says what was checked for accessibility, and what was not.

## Privacy

- Your PDF is read in memory and dropped. It is never written to disk.
- Your name, student ID, birth date and address are not read into the result, logged or stored.
- Your courses and plan stay in the memory of the browser tab. Closing it clears them. You can save them to a file on your own computer, without your name or ID.
- For an audit, a graph or a plan, the browser sends your course list to the server, which computes the answer and keeps nothing.
- There are no accounts, cookies, analytics or third-party scripts.
- Tests, screenshots and the demo transcript use invented students only. Never add a real transcript to an issue or a pull request.

## Data sources

All requirements come from official University pages: the Academic Bulletin, the Carolina Core and Founding Documents lists, the academic regulations, and the University Advising Center's major maps. Every record keeps its source links and the date it was read, and the app shows both.

- The pipeline obeys robots.txt, sends one request at a time and keeps a local cache.
- When two official sources disagree, the audit follows the bulletin and the difference stays on the list. It is never settled silently.
- The repository stores facts in our own structure. It does not copy course descriptions, PDFs or whole pages. The one exception is short: when a prerequisite could not be read as a rule, the record keeps its sentence, so that you can read it.

[docs/DATA_SOURCES.md](docs/DATA_SOURCES.md) lists each source, and what we do not fetch. To rebuild a year:

```sh
python -m pipeline build --year 2026-2027 --all
python -m pipeline coverage
```

## How it was built

Three AI model families (Claude, Gemini and GPT) wrote and reviewed the code under the owner's direction. No model reviews its own work. [ORCHESTRATION.md](ORCHESTRATION.md) is the log of tasks, reviews and disagreements. [docs/REMAINING.md](docs/REMAINING.md) lists what is unfinished and [CHANGELOG.md](CHANGELOG.md) what has been merged.

## License

The repository has no license yet, so all rights are reserved. [PUBLIC_RELEASE_CHECKLIST.md](PUBLIC_RELEASE_CHECKLIST.md) recommends one and holds the results of the release audit. University names and catalog facts belong to their owners.
