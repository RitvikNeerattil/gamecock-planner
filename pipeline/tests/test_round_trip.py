from datetime import UTC, datetime
from pathlib import Path

from gamecock.domain.base import HourRange
from gamecock.domain.catalog import (
    CarolinaCore,
    CoreCredit,
    Course,
    Manifest,
    Program,
    Regulations,
    ResidencyBand,
)
from gamecock.domain.prerequisites import PrereqAll, PrereqAny, PrereqCourse
from gamecock.domain.requirements import AllNode, AnyNode, CourseNode
from pydantic import HttpUrl

from pipeline.catalog import Catalog, read_catalog, write_catalog
from pipeline.core import CoreDetails, FoundationalEntry, IntegrativeEntry
from pipeline.fetch import Response, digest
from pipeline.prerequisites import parse_prerequisite


def fixture_catalog() -> Catalog:
    now = datetime(2026, 9, 9, tzinfo=UTC)
    url = "https://academicbulletins.sc.edu/undergraduate/fictitious/"
    source = Response(url, b"fixture", now, digest(b"fixture")).source()
    hours = HourRange(min=3, max=3)
    leaf = CourseNode(id="course", label="TEST 201", course="TEST 201")
    root = AllNode(
        id="major",
        label="Major",
        component="major",
        source_ids=(source.id,),
        children=(AnyNode(id="pick", label="Pick", children=(leaf,)),),
    )
    course = Course(
        code="TEST 201",
        title="Test Studies",
        hours=hours,
        url=HttpUrl(url),
        prerequisites=PrereqAny(items=(PrereqCourse(course="TEST 101"),)),
    )
    return Catalog(
        manifest=Manifest(
            year="2026-2027", updated_at=now, program_count=1, course_count=1, sources=(source,)
        ),
        courses=(course,),
        programs=(
            Program(
                id="test-ba",
                year="2026-2027",
                kind="major",
                title="Test, B.A.",
                college="Test College",
                total_hours=hours,
                requirements=(root,),
                sources=(source,),
                trust="ingested",
            ),
        ),
        core=CarolinaCore(
            year="2026-2027",
            minimum_hours=31,
            max_overlays=2,
            outcomes=(),
            founding_documents=("TEST 201",),
            sources=(source,),
        ),
        core_details=CoreDetails(
            source=source,
            foundational=(
                FoundationalEntry(
                    course="TEST 201",
                    credit=(CoreCredit(outcome="AIU", effective_from="Fall 2026"),),
                ),
            ),
            integrative=(
                IntegrativeEntry(college="Test College", major="Test, B.A.", courses=("TEST 201",)),
            ),
        ),
        regulations=Regulations(
            year="2026-2027",
            residency=(ResidencyBand(total_hours=hours, minimum_hours=1),),
            major_residency_share=0.5,
            minor_residency_share=0.5,
            max_remedial_number=100,
            max_forgiven_courses=2,
            exclusive_components=("major",),
            sources=(source,),
        ),
    )


def test_catalog_write_read_preserves_discriminators(tmp_path: Path) -> None:
    original = fixture_catalog()
    write_catalog(tmp_path, original)
    assert read_catalog(tmp_path / "2026-2027") == original


def test_semicolon_separates_graded_alternative_groups() -> None:
    result = parse_prerequisite("C or better in TEST 101 or TEST 103 ; D or better in TEST 202")
    assert result == PrereqAll(
        items=(
            PrereqAny(
                items=(
                    PrereqCourse(course="TEST 101", min_grade="C"),
                    PrereqCourse(course="TEST 103", min_grade="C"),
                )
            ),
            PrereqCourse(course="TEST 202", min_grade="D"),
        )
    )
