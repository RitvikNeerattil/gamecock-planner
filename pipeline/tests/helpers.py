"""Small bulletin pages and short text forms of what the parser makes of them."""

from datetime import UTC, datetime

from gamecock.domain.base import HourRange
from gamecock.domain.catalog import Course

from pipeline.fetch import Response, digest

NOW = datetime(2026, 12, 29, tzinfo=UTC)
BULLETIN = "https://academicbulletins.sc.edu/undergraduate/demo/demo-studies-ba/"


def response(url: str, html: str) -> Response:
    body = html.encode("utf-8")
    return Response(url=url, body=body, retrieved_at=NOW, sha256=digest(body))


def hours(low: float, high: float | None = None) -> HourRange:
    return HourRange(min=low, max=low if high is None else high)


def course(code: str, credits: float = 3, **more: object) -> Course:
    return Course.model_validate(
        {"code": code, "title": code, "hours": hours(credits), "url": BULLETIN, **more}
    )


def _row(line: str) -> str:
    """``## Band``, ``# Smaller band``, ``MATH 141 | 4`` and, with ``>``, an indented row."""
    for mark, name in (("## ", "areaheader"), ("# ", "areasubheader")):
        if line.startswith(mark):
            label = line.removeprefix(mark)
            return f'<tr class="{name}"><td colspan="2">{label}</td><td></td></tr>'
    indented, line = line.startswith("> "), line.removeprefix("> ")
    label, _, amount = (part.strip() for part in line.partition("|"))
    other = ' class="orclass"' if label.startswith("or ") else ""
    listed = label.removeprefix("or ")[:4].isupper() and label[-3:].strip("L").isdigit()
    if indented:
        label = f'<div class="blockindent">{label}</div>'
    if listed:
        cells = f'<td class="codecol">{label}</td><td>Title</td>'
    else:
        cells = f'<td colspan="2">{label}</td>'
    return f'<tr{other}>{cells}<td class="hourscol">{amount}</td></tr>'


def table(lines: str) -> str:
    rows = "".join(_row(line.strip()) for line in lines.strip().splitlines())
    return f'<table class="sc_courselist"><tbody>{rows}</tbody></table>'


def page(
    body: str, *, title: str = "Demo Studies, B.A.", total: str = "120", url: str = BULLETIN
) -> Response:
    """A program page. ``body`` is HTML when it has tags, and table rows otherwise."""
    body = body if "<" in body else table(body)
    return response(
        url,
        f'<html><body><h1 class="page-title">{title}</h1><div id="requirementstextcontainer">'
        f"<h2>Requirements ({total} hours)</h2>{body}</div></body></html>",
    )


def _selector(node) -> str:
    f = node.filter
    parts = [*f.courses, *(f"CC-{o}" for o in f.outcomes)]
    parts += [f"{r.subject or '*'} {r.min_number}-{r.max_number}" for r in f.ranges]
    parts += [f"not {code}" for code in f.exclude_courses]
    return ", ".join(parts)


def shape(node) -> str:
    """One line for a requirement: ``all(MATH 141, 2 of (A | B), 9h of [MATH 500-599])``."""
    children = [shape(child) for child in getattr(node, "children", ())]
    match node.type:
        case "course":
            text = node.course
        case "credits":
            text = f"{node.required_hours:g}h of [{_selector(node)}]"
        case "count":
            text = f"{node.n} of [{_selector(node)}]"
        case "any":
            text = f"{node.n} of ({' | '.join(children)})"
        case "all":
            text = f"all({', '.join(children)})"
        case _:
            text = f"ask({node.label})"
    if node.min_grade:
        text += f">={node.min_grade}"
    return ("optional " if node.optional else "") + text
