"""Extract the published university-wide audit settings."""

from __future__ import annotations

import re

from gamecock.domain.catalog import Regulations, ResidencyBand

from pipeline.discover import soup, text
from pipeline.facts import printed_hours
from pipeline.fetch import Response


def parse_regulations(response: Response, year: str) -> Regulations:
    page = soup(response)
    heading = next((h for h in page.select("h3, h4, h5") if "In-Residence Chart" in text(h)), None)
    table = heading.find_next("table") if heading else None
    if table is None:
        raise ValueError("Undergraduate regulations have no in-residence chart")
    bands: list[ResidencyBand] = []
    for row in table.select("tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) != 2:
            continue
        total, minimum = (printed_hours(text(cell)) for cell in cells)
        if total is None or minimum is None:
            raise ValueError("Unreadable total or minimum in the residency chart")
        bands.append(ResidencyBand(total_hours=total, minimum_hours=minimum.min))
    content = text(page.select_one("#textcontainer") or page)
    floor = re.search(r"courses numbered\s+(\d+)\s+or below", content, re.I)
    forgiveness = re.search(
        r"maximum of\s+(two|\d+)\s+courses[^.]{0,90}not to exceed", content, re.I
    )
    residency = re.search(
        r"at least half of the hours in the student.s major courses and in "
        r"the student.s minor courses",
        content,
        re.I,
    )
    exclusive = re.search(
        r"courses may not be applied toward more than one required academic "
        r"program component\s*\(Carolina Core, College Requirements, Program "
        r"Requirements, Major Requirements\)",
        content,
        re.I,
    )
    if floor is None or forgiveness is None or residency is None or exclusive is None:
        raise ValueError("A published undergraduate regulation is missing or has changed wording")
    return Regulations(
        year=year,
        residency=tuple(bands),
        major_residency_share=0.5,
        minor_residency_share=0.5,
        max_remedial_number=int(floor[1]),
        max_forgiven_courses=2 if forgiveness[1].lower() == "two" else int(forgiveness[1]),
        exclusive_components=("carolina_core", "college", "program", "major"),
        sources=(response.source(kind="regulation"),),
    )
