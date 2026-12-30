from datetime import UTC, datetime

from gamecock.audit.normalize import Catalog
from gamecock.domain.catalog import CarolinaCore, Course, Program, Regulations
from gamecock.domain.student import AuditRequest, CourseRecord

YEAR = "2026-2027"
NOW = datetime(2026, 9, 1, tzinfo=UTC)
SOURCE = {
    "id": "pub",
    "kind": "bulletin",
    "url": "https://example.edu/a",
    "retrieved_at": NOW,
    "sha256": "a" * 64,
}
A, B, C, D = "DEMO 201", "DEMO 202", "DEMO 203", "DEMO 204"


def hours(n):
    return {"min": n, "max": n}


def course(code, credits=3, **kwargs):
    return Course.model_validate(
        dict(code=code, title=code, hours=hours(credits), url=SOURCE["url"], **kwargs)
    )


def record(code, rid=None, grade="A", credits=3, status="completed", **kwargs):
    return CourseRecord(
        id=rid or code, code=code, hours=credits, status=status, grade=grade, **kwargs
    )


def node(key, kind="course", **kwargs):
    return dict(id=key, label=key, type=kind, **kwargs)


def named(key, code, **kwargs):
    return node(key, course=code, **kwargs)


def credits(key, n=3, selector=None, **kwargs):
    return node(key, "credits", required_hours=n, filter=selector or {"ranges": [{}]}, **kwargs)


def program(*roots, pid="main", total=3, kind="major", **kwargs):
    return Program.model_validate(
        dict(
            id=pid,
            year=YEAR,
            kind=kind,
            title=pid,
            college="Demo",
            total_hours=hours(total),
            requirements=[{"component": kind} | n for n in roots],
            sources=[SOURCE],
            trust="ingested",
            **kwargs,
        )
    )


def setup(programs, records, courses=None, *, core=None, regs=None, **kwargs):
    catalog = Catalog(
        courses=tuple(courses if courses is not None else (course(c) for c in (A, B, C, D))),
        programs=tuple(programs),
        core=CarolinaCore.model_validate(
            dict(
                year=YEAR,
                minimum_hours=0,
                max_overlays=2,
                outcomes=[
                    dict(label=x, outcome=x, hours=3, overlay_allowed=x != "SCI")
                    for x in ("AIU", "GHS", "SCI", "ARP", "GSS", "INF")
                ],
                founding_documents=[A],
                sources=[SOURCE],
            )
            | (core or {})
        ),
        regulations=Regulations.model_validate(
            dict(
                year=YEAR,
                residency=[dict(total_hours={"min": 0, "max": 200}, minimum_hours=0)],
                major_residency_share=0,
                minor_residency_share=0,
                max_remedial_number=100,
                max_forgiven_courses=2,
                exclusive_components=["major", "carolina_core", "college", "program"],
                sources=[SOURCE],
            )
            | (regs or {})
        ),
        updated_at=NOW,
    )
    request = AuditRequest(
        year=YEAR, program_ids=tuple(p.id for p in programs), records=tuple(records), **kwargs
    )
    return request, catalog
