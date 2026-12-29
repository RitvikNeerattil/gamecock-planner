from collections.abc import Iterable

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from gamecock.catalog.database import CarolinaCoreRow, CatalogYearRow, CourseRow, ProgramRow
from gamecock.catalog.repository import Catalog
from gamecock.domain.base import subject_of
from gamecock.domain.catalog import CarolinaCore, Course, Manifest, Program, Regulations


class PostgresCatalogRepository:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def list_years(self) -> list[str]:
        with Session(self.engine) as session:
            return list(session.scalars(select(CatalogYearRow.year).order_by(CatalogYearRow.year)))

    def get_catalog(self, year: str) -> Catalog | None:
        # One snapshot prevents a concurrent seed from mixing catalog editions.
        engine = self.engine.execution_options(isolation_level="REPEATABLE READ")
        with Session(engine) as session:
            year_row = session.get(CatalogYearRow, year)
            if year_row is None:
                return None
            core = session.get_one(CarolinaCoreRow, year)
            programs = session.scalars(
                select(ProgramRow.document).where(ProgramRow.year == year).order_by(ProgramRow.id)
            )
            courses = session.scalars(
                select(CourseRow.document).where(CourseRow.year == year).order_by(CourseRow.code)
            )
            return Catalog(
                Manifest.model_validate(year_row.manifest),
                tuple(Program.model_validate(document) for document in programs),
                tuple(Course.model_validate(document) for document in courses),
                CarolinaCore.model_validate(core.document),
                Regulations.model_validate(year_row.regulations)
                if year_row.regulations is not None
                else None,
            )

    def seed(self, catalogs: Iterable[Catalog]) -> None:
        # Upsert the parent first to serialize concurrent writers for each year.
        with Session(self.engine) as session, session.begin():
            for catalog in sorted(catalogs, key=lambda entry: entry.manifest.year):
                year = catalog.manifest.year
                manifest = insert(CatalogYearRow).values(
                    year=year,
                    manifest=catalog.manifest.model_dump(mode="json"),
                    regulations=catalog.regulations.model_dump(mode="json")
                    if catalog.regulations
                    else None,
                )
                session.execute(
                    manifest.on_conflict_do_update(
                        index_elements=[CatalogYearRow.year],
                        set_={
                            "manifest": manifest.excluded.manifest,
                            "regulations": manifest.excluded.regulations,
                        },
                    )
                )
                core = insert(CarolinaCoreRow).values(
                    year=year, document=catalog.carolina_core.model_dump(mode="json")
                )
                session.execute(
                    core.on_conflict_do_update(
                        index_elements=[CarolinaCoreRow.year],
                        set_={"document": core.excluded.document},
                    )
                )
                session.execute(delete(ProgramRow).where(ProgramRow.year == year))
                session.execute(delete(CourseRow).where(CourseRow.year == year))
                session.add_all(
                    ProgramRow(
                        year=year,
                        id=program.id,
                        kind=program.kind,
                        title=program.title,
                        college=program.college,
                        trust=program.trust,
                        document=program.model_dump(mode="json"),
                    )
                    for program in catalog.programs
                )
                session.add_all(
                    CourseRow(
                        year=year,
                        code=course.code,
                        subject=subject_of(course.code),
                        title=course.title,
                        document=course.model_dump(mode="json"),
                    )
                    for course in catalog.courses
                )
