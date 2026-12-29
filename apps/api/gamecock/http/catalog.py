"""Read-only catalog routes. They hold no student data, so any cache may keep them briefly."""

from collections.abc import Iterator
from datetime import datetime
from typing import Annotated, cast

from fastapi import APIRouter, Path, Query, Request, Response
from pydantic import Field
from sqlalchemy.exc import SQLAlchemyError
from starlette.responses import JSONResponse

from gamecock.catalog.repository import Catalog, CatalogRepository
from gamecock.domain.base import CatalogYear, CourseCode, HourRange, Model, Slug, number_of
from gamecock.domain.catalog import (
    Course,
    Discrepancy,
    Program,
    ProgramKind,
    ProgramSummary,
    SummaryTrust,
)
from gamecock.domain.prerequisites import PrereqOther, iter_prereq_nodes
from gamecock.domain.requirements import (
    AnyNode,
    AttestNode,
    CoreOutcome,
    RequirementNode,
    iter_nodes,
)
from gamecock.http.errors import ErrorDetail, error_response

CACHE = "public, max-age=300"

router = APIRouter()


class TrustCounts(Model):
    verified: int
    ingested: int
    not_yet: int


class YearMeta(Model):
    year: CatalogYear
    updated_at: datetime
    course_count: int
    programs: TrustCounts


class Meta(Model):
    catalog_years: tuple[CatalogYear, ...]
    years: tuple[YearMeta, ...]


class ProgramList(Model):
    year: CatalogYear
    programs: tuple[ProgramSummary, ...] = Field(description="Sorted by title.")


class AttestPrompt(Model):
    ref: str = Field(description="Send it in `attested` when the student confirms it.")
    label: str
    prompt: str


class ChoiceOption(Model):
    ref: str = Field(description="Send it in `choices` when the student picks it.")
    label: str
    fallback: bool = Field(description="A published substitution, not a normal option.")


class ProgramChoice(Model):
    ref: str
    label: str
    pick: int = Field(description="How many options are needed.")
    options: tuple[ChoiceOption, ...]


class ProgramDetail(Model):
    summary: ProgramSummary
    program: Program | None = Field(
        description="None when `summary.trust` is `not_yet`. Its top-level requirements each "
        "carry a `component`, which is how the Carolina Core panel is found."
    )
    attests: tuple[AttestPrompt, ...]
    choices: tuple[ProgramChoice, ...]
    discrepancies: tuple[Discrepancy, ...]
    updated_at: datetime


class CourseSummary(Model):
    code: CourseCode
    title: str
    hours: HourRange
    core: tuple[CoreOutcome, ...]


class CourseList(Model):
    year: CatalogYear
    total: int = Field(description="Matches before `limit` and `offset`.")
    courses: tuple[CourseSummary, ...]


class CourseDetail(Course):
    unparsed: tuple[str, ...] = Field(
        description="Printed conditions we could not structure. The same text is an `other` item "
        "in `prerequisites` or `corequisites`. An advisor must review it."
    )
    updated_at: datetime


Year = Annotated[CatalogYear, Query(description="Catalog year, for example 2026-2027.")]
Text = Annotated[str, Query(max_length=100)]
Number = Annotated[int, Query(ge=0, le=999)]


def _errors(*statuses: int) -> dict[int | str, dict[str, object]]:
    return {status: {"model": ErrorDetail} for status in statuses}


def load_catalog(request: Request, year: str) -> Catalog | JSONResponse:
    repository = cast(CatalogRepository, request.app.state.catalog)
    try:
        catalog = repository.get_catalog(year)
    except SQLAlchemyError:
        return error_response(503, "catalog-unavailable", "Catalog unavailable.")
    return catalog or error_response(422, "unknown-year", "Choose an available catalog year.")


@router.get("/api/v1/meta", response_model=Meta, responses=_errors(503), operation_id="getMeta")
def meta(request: Request, response: Response) -> Meta | JSONResponse:
    repository = cast(CatalogRepository, request.app.state.catalog)
    years = []
    try:
        for year in repository.list_years():
            if catalog := repository.get_catalog(year):
                trust = [row.trust for row in catalog.program_index]
                counts = TrustCounts(
                    verified=trust.count("verified"),
                    ingested=trust.count("ingested"),
                    not_yet=trust.count("not_yet"),
                )
                years.append(
                    YearMeta(
                        year=year,
                        updated_at=catalog.manifest.updated_at,
                        course_count=len(catalog.courses),
                        programs=counts,
                    )
                )
    except SQLAlchemyError:
        return error_response(503, "catalog-unavailable", "Catalog unavailable.")
    response.headers["Cache-Control"] = CACHE
    return Meta(catalog_years=tuple(y.year for y in years), years=tuple(years))


@router.get(
    "/api/v1/programs",
    response_model=ProgramList,
    responses=_errors(422, 503),
    operation_id="listPrograms",
)
def programs(
    request: Request,
    response: Response,
    year: Year,
    q: Text = "",
    kind: ProgramKind | None = None,
    trust: SummaryTrust | None = None,
) -> ProgramList | JSONResponse:
    catalog = load_catalog(request, year)
    if isinstance(catalog, JSONResponse):
        return catalog
    words = q.casefold().split()
    rows = [
        row
        for row in catalog.program_index
        if kind in (None, row.kind)
        and trust in (None, row.trust)
        and all(w in f"{row.title} {row.college}".casefold() for w in words)
    ]
    response.headers["Cache-Control"] = CACHE
    return ProgramList(year=year, programs=tuple(sorted(rows, key=lambda r: (r.title, r.id))))


@router.get(
    "/api/v1/programs/{program_id}",
    response_model=ProgramDetail,
    responses=_errors(404, 422, 503),
    operation_id="getProgram",
)
def program(
    request: Request, response: Response, program_id: Annotated[Slug, Path()], year: Year
) -> ProgramDetail | JSONResponse:
    catalog = load_catalog(request, year)
    if isinstance(catalog, JSONResponse):
        return catalog
    summary = next((row for row in catalog.program_index if row.id == program_id), None)
    if summary is None:
        return error_response(404, "unknown-program", "This program is not in this catalog year.")
    record = next((p for p in catalog.programs if p.id == program_id), None)
    nodes = tuple(_nodes(record)) if record else ()
    response.headers["Cache-Control"] = CACHE
    return ProgramDetail(
        summary=summary,
        program=record,
        attests=tuple(
            AttestPrompt(ref=f"{program_id}/{n.id}", label=n.label, prompt=n.prompt)
            for n in nodes
            if isinstance(n, AttestNode)
        ),
        choices=tuple(
            ProgramChoice(
                ref=f"{program_id}/{n.id}",
                label=n.label,
                pick=n.n,
                options=tuple(
                    ChoiceOption(ref=f"{program_id}/{c.id}", label=c.label, fallback=c.fallback)
                    for c in n.children
                    if not c.optional
                ),
            )
            for n in nodes
            if isinstance(n, AnyNode)
        ),
        discrepancies=tuple(d for d in catalog.discrepancies if d.program_id == program_id),
        updated_at=catalog.manifest.updated_at,
    )


def _nodes(record: Program) -> Iterator[RequirementNode]:
    if record.prerequisites:
        yield from iter_nodes(record.prerequisites)
    for root in record.requirements:
        yield from iter_nodes(root)


@router.get(
    "/api/v1/courses",
    response_model=CourseList,
    responses=_errors(422, 503),
    operation_id="listCourses",
)
def courses(
    request: Request,
    response: Response,
    year: Year,
    q: Text = "",
    subject: Annotated[str | None, Query(pattern=r"^[A-Z]{4}$")] = None,
    outcome: CoreOutcome | None = None,
    min_number: Number = 0,
    max_number: Number = 999,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> CourseList | JSONResponse:
    """Codes that start with `q` come first, then titles that contain every word of it."""
    catalog = load_catalog(request, year)
    if isinstance(catalog, JSONResponse):
        return catalog
    words = q.casefold().split()
    prefix = "".join(q.split()).replace("-", "").upper()
    by_code, by_title = [], []
    for course in catalog.courses:
        if (
            (subject and not course.code.startswith(f"{subject} "))
            or not min_number <= (number_of(course.code) or 0) <= max_number
            or (outcome and outcome not in {c.outcome for c in course.core})
        ):
            continue
        if course.code.replace(" ", "").startswith(prefix):
            by_code.append(course)
        elif all(w in f"{course.code} {course.title}".casefold() for w in words):
            by_title.append(course)
    found = by_code + by_title
    response.headers["Cache-Control"] = CACHE
    return CourseList(
        year=year,
        total=len(found),
        courses=tuple(
            CourseSummary(
                code=c.code, title=c.title, hours=c.hours, core=tuple(x.outcome for x in c.core)
            )
            for c in found[offset : offset + limit]
        ),
    )


@router.get(
    "/api/v1/courses/{code}",
    response_model=CourseDetail,
    responses=_errors(404, 422, 503),
    operation_id="getCourse",
)
def course(
    request: Request, response: Response, code: Annotated[CourseCode, Path()], year: Year
) -> CourseDetail | JSONResponse:
    catalog = load_catalog(request, year)
    if isinstance(catalog, JSONResponse):
        return catalog
    found = next((c for c in catalog.courses if c.code == code), None)
    if found is None:
        return error_response(404, "unknown-course", "This course is not in this catalog year.")
    unparsed = [
        n.text
        for expr in (found.prerequisites, found.corequisites)
        for n in iter_prereq_nodes(expr)
        if isinstance(n, PrereqOther)
    ]
    response.headers["Cache-Control"] = CACHE
    return CourseDetail(
        **dict(found), unparsed=tuple(unparsed), updated_at=catalog.manifest.updated_at
    )
