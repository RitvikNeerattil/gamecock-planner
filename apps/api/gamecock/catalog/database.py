from sqlalchemy import ForeignKey, String, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from gamecock.settings import Settings


class Base(DeclarativeBase):
    pass


class CatalogYearRow(Base):
    __tablename__ = "catalog_years"

    year: Mapped[str] = mapped_column(String(9), primary_key=True)
    manifest: Mapped[dict[str, object]] = mapped_column(JSONB)


class ProgramRow(Base):
    __tablename__ = "programs"

    year: Mapped[str] = mapped_column(
        ForeignKey("catalog_years.year", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[str] = mapped_column(String, primary_key=True, index=True)
    kind: Mapped[str] = mapped_column(String, index=True)
    title: Mapped[str] = mapped_column(String, index=True)
    college: Mapped[str] = mapped_column(String, index=True)
    trust: Mapped[str] = mapped_column(String, index=True)
    document: Mapped[dict[str, object]] = mapped_column(JSONB)


class CourseRow(Base):
    __tablename__ = "courses"

    year: Mapped[str] = mapped_column(
        ForeignKey("catalog_years.year", ondelete="CASCADE"), primary_key=True
    )
    code: Mapped[str] = mapped_column(String, primary_key=True, index=True)
    subject: Mapped[str] = mapped_column(String, index=True)
    title: Mapped[str] = mapped_column(String, index=True)
    document: Mapped[dict[str, object]] = mapped_column(JSONB)


class CarolinaCoreRow(Base):
    __tablename__ = "carolina_core"

    year: Mapped[str] = mapped_column(
        ForeignKey("catalog_years.year", ondelete="CASCADE"), primary_key=True
    )
    document: Mapped[dict[str, object]] = mapped_column(JSONB)


class RegulationsRow(Base):
    __tablename__ = "regulations"

    year: Mapped[str] = mapped_column(
        ForeignKey("catalog_years.year", ondelete="CASCADE"), primary_key=True
    )
    document: Mapped[dict[str, object]] = mapped_column(JSONB)


class DiscrepancyRow(Base):
    __tablename__ = "discrepancies"

    year: Mapped[str] = mapped_column(
        ForeignKey("catalog_years.year", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[str] = mapped_column(String, primary_key=True)
    document: Mapped[dict[str, object]] = mapped_column(JSONB)


class ProgramIndexRow(Base):
    __tablename__ = "program_index"

    year: Mapped[str] = mapped_column(
        ForeignKey("catalog_years.year", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[str] = mapped_column(String, primary_key=True, index=True)
    kind: Mapped[str] = mapped_column(String, index=True)
    title: Mapped[str] = mapped_column(String, index=True)
    college: Mapped[str] = mapped_column(String, index=True)
    trust: Mapped[str] = mapped_column(String, index=True)
    document: Mapped[dict[str, object]] = mapped_column(JSONB)


def make_engine(settings: Settings) -> Engine:
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_timeout=5,
        connect_args={"connect_timeout": 3},
        hide_parameters=True,
    )
