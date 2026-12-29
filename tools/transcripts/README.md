# Synthetic transcript tools

Use Python 3.14 with the API installed in a virtual environment. From the repository root run

```sh
python -m pip install -e "apps/api[dev]"
python -m tools.transcripts.generate sample --seed 7 --scenario wrapped --layout 6
python -m tools.transcripts.measure -n 200 --workers 8
```

Generation writes a synthetic PDF and a matching JSON file at the chosen prefix. The sample
models general Banner conventions. Its wording and positions have not been verified against
USC. Keep all PDFs and private records out of version control.

Seeds select scenarios cyclically, then advance through eight layouts. Layout bits change
font and grade order, repeat the page header, or swap subject and course and split a term.
The generator calculates expected results separately from the parser. For independent
fixtures, `tools.transcripts.generate.draw(lines)` renders a string as a heading, a dictionary
of x coordinates and strings as a row, and `None` as a page break. Coordinates are points
on a 612 by 792 page.

The benchmark compares records in sequence, charging missing and extra rows as errors.
Transcript equality includes the two totals, match flag and issues. Times include launching
one isolated parser process per PDF. Wall time also includes generation.

## Offline check

Run `python -B -m tools.transcripts.check_local PATH` locally. The checker prints only
counts, terms, short unknown grade tokens and the totals comparison. Keep the file offline.
Never send the PDF or identifying details in a bug report.

## Interpretation

The route accepts one multipart field named `file` with media type `application/pdf`.
The 10 MiB request limit includes the multipart envelope. Parsing permits up to 30 pages,
20,000 cross-reference entries, 50,000 characters per page and five seconds per subprocess.
POSIX workers cap address space at 1 GiB. Each API process handles up to eight uploads at
once, of which two can be parsing. An upload must arrive within 60 seconds. A busy process
returns 503 with a five-second retry interval.

Attempted hours include graded USC attempts and recognised transfer and exam credit.
W, I, NR, AUD, in-progress and unresolved rows are excluded. Forgiveness (E) suppresses GPA points and
GPA hours. Other attempts retain their GPA contribution. For marked repeats (I, E or A),
the last successful attempt in document order earns credit. Unmarked duplicates retain
credit with a possible-repeat notice for catalog review. Placeholders such as 1XX and TRN are
not deduplicated. The comparison uses the overall totals row. A missing overall row
leaves the comparison unknown. A zero GPA denominator yields an empty computed GPA,
which compares equal to a printed zero. A printed GPA matches when it equals the computed one
rounded or cut to two, three or four places.

Review parsed courses before use. The parser expects labelled tables and horizontal text.
It cannot reliably distinguish a repeatable course from a repeat of the same code, resolve
catalog equivalences, or infer arbitrary missing columns. Unknown grades require confirmation.
