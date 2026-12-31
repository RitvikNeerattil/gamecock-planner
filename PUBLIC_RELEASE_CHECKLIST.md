# Public release checklist

Audit of 2026-12-30 and 31. The last scans covered everything up to commit `805c8cd` and this checklist. The repository has been public since 2026-12-29, at the owner's request, so this checks what everyone can already see.

**Result: no secrets, no real transcript and no student data were found, in any version of any file.** History did not need a rewrite for any of these. Six decisions are left for the owner, listed first.

## For the owner to decide

1. **Your email address is public in the commit history.** 180 of the 199 commits carry your personal address as author and committer. To keep it out of new commits, turn on "Keep my email addresses private" on GitHub and set `git config user.email` to the noreply address shown there. Removing it from old commits means rewriting all of the history and force-pushing. That breaks existing clones and links to commits, and GitHub can keep the old commits reachable through pull requests until its support removes them. This audit did not rewrite anything.
2. **Choose a license.** Without one, there is no general permission to reuse the code. GitHub's terms only let people view and fork it. Recommended: MIT, with a note that it covers the code and not the catalog facts, the course and program titles, or the University's names. See [Licenses](#licenses).
3. **Consider asking the University.** sc.edu says its content may not be redistributed without permission. The repository holds facts and links, not pages, but whether that is enough is a legal question this audit cannot answer. "Gamecock" is also a name the University uses, so ask about the name of the app at the same time.
4. **Protect `main`.** It has no branch protection. Require a pull request and the five CI checks, and block force pushes.
5. **Turn on Dependabot alerts and security updates.** Security updates are off. The state of alerts could not be read with the access used here.
6. **Turn off the wiki** if you do not plan to use it. It is on by default.

## Secrets

| Check | Result |
| --- | --- |
| gitleaks 8.30.1 on a fresh mirror: every branch and every pull request ref | No leaks. 132 commits, 117 MB |
| gitleaks on the content of every file version, because the scan above skips the 67 merge commits | No leaks. 6,726 file versions, 311 MB |
| The same tool on a planted AWS key and GitHub token | Both found |
| GitHub secret scanning and push protection | On, 0 open alerts |
| `.env` files, keys, certificates, databases, logs, archives, in any commit | None. Only `.env.example`. Its database password, `gamecock-dev`, is a public default for local use and must be changed for a deployment |
| Logs of the 125 CI runs up to 2026-12-30 | No secrets or personal data |
| CI artifacts and releases | None |
| Default permission of the GitHub Actions token | Read only |

## Personal data

A script searched every file version in the history for email addresses, phone numbers, Social Security numbers, student IDs, street addresses, local file paths and the owner's names. A planted example of each kind except the owner's names and a Social Security number was found.

| Kind | Found |
| --- | --- |
| Email addresses, phone numbers, Social Security numbers, local paths | None |
| Student IDs | `X00000000` to `X00000012`, all in the invented test transcripts |
| Street addresses | Only invented ones in the test transcripts and the generator, such as "42 Pagebreak Ave" and "000 Imaginary Lane" |
| Names of students | Only invented ones, such as "Testina Placeholder" and "Example McFictional" |
| The owner's name | The GitHub address of the repository in README.md, RESUME_NOTES.md and docs/DEPLOYMENT.md |
| Commit messages | Only noreply addresses in the co-author lines |
| Commit authors | The owner's name and personal email address, see decision 1 |
| Titles, texts, comments and reviews of the pull requests | None |

A pattern search cannot recognize every name. The test students were also read one by one.

## Files

- **Screenshots:** the six in `docs/images` were made with the demo student. They show no name, ID or address, and the files carry no metadata.
- **Demo transcript:** `demo/invented-transcript.pdf` is the only PDF in the history. The generator in this repository made it, and a test checks that its content still matches the invented student.
- **Large files:** the largest is a course list of 2.5 MB. There are no other binaries than the PDF and the screenshots.

## Dependencies

- `npm audit`: 0 known vulnerabilities.
- `pip-audit`: 1 in the packages of the API and its development tools, which are those installed in a local environment without pip itself. It is in Pillow 13.0.0 (CVE-2026-137940). A crafted TIFF can crash a program that does image arithmetic with `ImageMath`. No fixed version exists yet. The app gets Pillow through pdfplumber and only extracts words. Reading the demo transcript did not load Pillow at all, and each PDF is read in a separate process. **Update Pillow when a fix is out.**
- **The Docker images were not scanned.** They also hold pip, Python, Node and Debian packages. pip 25.3 has known advisories. The app never runs pip, but check the images with a scanner before you hand them out, and rebuild them often on a server. CI prints the Python and npm packages of each build.
- Direct Python dependencies of the API are pinned, but the packages they bring in are not, so two builds can differ. The npm packages are locked.

## Licenses

Nothing found prevents the code from being released under MIT.

| Dependencies | Licenses |
| --- | --- |
| Python, in the API | Mostly MIT, BSD and Apache-2.0. Also MIT-CMU (Pillow), PSF-2.0 (typing-extensions) and **LGPL-3.0** (psycopg, psycopg-binary) |
| Python, in the pipeline only | MIT |
| Python, for development | MIT, BSD, Apache-2.0, and MPL-2.0 (hypothesis, pathspec, certifi) |
| npm, in the web app | MIT, Apache-2.0, ISC, BSD, 0BSD. Also CC-BY-4.0 (caniuse-lite data). Next.js installs an optional image library under **LGPL-3.0**. The app does not use it, the build leaves it out, and CI checks that it is not in the image |
| npm, for development | The same kinds, plus MPL-2.0 (axe and others), BlueOak, CC0 and Python-2.0 |

The repository contains none of this code, so publishing the source passes nothing on. **Built Docker images are not ready to hand out.** They contain these packages, the LGPL database driver among them, and the web build drops the license files of the npm packages it copies. Before you publish an image, add those texts and follow the LGPL for psycopg. Running the images on your own server is not affected.

## University content

- The catalog stores facts in our own structure: codes, titles, hours, grades and rules. It has no course descriptions, page text, PDFs or logos.
- Prerequisite phrases that the parser could not read are kept word for word, so a reader can see what was missed. They are fragments of at most about 140 characters.
- Every program links to its official sources with the date they were read. [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md) lists the sources and the rules for fetching them.
- The README and every page of the app say that this is unofficial and not affiliated with the University.

## Before a deployment

The [deployment guide](docs/DEPLOYMENT.md) covers passwords, HTTPS, request limits and proxy headers. Two things are untested: its proxy examples on a real server, and the app with a real screen reader. No program is marked `verified`, and [docs/DATA_DISCREPANCIES.md](docs/DATA_DISCREPANCIES.md) lists 213 open differences between official sources.

## To repeat the scans

Run these from a checkout of this repository. They cover every branch and pull request ref.

```sh
git clone --mirror https://github.com/RitvikNeerattil/gamecock-planner.git audit
gitleaks git audit --log-opts="--all" --redact
git -C audit cat-file --batch-all-objects --batch-check='%(objectname) %(objecttype)' \
  | awk '$2=="blob"{print $1}' | git -C audit cat-file --batch='' | gitleaks stdin --redact
```

Personal data, with the owner's names as the extra pattern. It prints the refs it covered, then for each kind the number of different matches and up to 50 of them, each with one file that has it. It searches for patterns, so a person has to judge the matches, and an address or a number written in an unusual way can be missed:

```sh
python -m tools.scan_history audit --also "first name|last name"
```

The logs of CI and the text of pull requests are not in Git. The logs were saved with `gh run view <id> --log` and the texts with `gh api`. Both were searched for email addresses, local file paths, the owner's names and the usual beginnings of tokens.

Vulnerabilities, from `apps/web` and from the environment of the API:

```sh
npm audit
python -m pip freeze --exclude-editable > installed.txt
pip-audit -r installed.txt --no-deps --disable-pip
```
