"""Prerequisite expressions: an and/or tree over courses."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated, Literal

from pydantic import Field

from gamecock.domain.base import CourseCode, Model
from gamecock.domain.grades import MinGrade
from gamecock.domain.requirements import SubjectRange


class PrereqCourse(Model):
    op: Literal["course"] = "course"
    course: CourseCode
    min_grade: MinGrade | None = None
    concurrent: bool = Field(default=False, description="May be taken in the same term.")


class PrereqRange(Model):
    """Any one course in a range, for example "MATH 111 or higher"."""

    op: Literal["range"] = "range"
    range: SubjectRange
    min_grade: MinGrade | None = None
    concurrent: bool = False


class PrereqOther(Model):
    """A condition that is not a course, or text the grammar does not cover."""

    op: Literal["other"] = "other"
    text: str = Field(min_length=1, max_length=400)


class PrereqAll(Model):
    op: Literal["all"] = "all"
    items: tuple[PrereqExpr, ...] = Field(min_length=1)


class PrereqAny(Model):
    op: Literal["any"] = "any"
    items: tuple[PrereqExpr, ...] = Field(min_length=1)


type PrereqExpr = Annotated[
    PrereqCourse | PrereqRange | PrereqOther | PrereqAll | PrereqAny, Field(discriminator="op")
]

PrereqAll.model_rebuild()
PrereqAny.model_rebuild()


def iter_prereq_courses(expr: PrereqExpr | None) -> Iterator[PrereqCourse]:
    match expr:
        case PrereqCourse():
            yield expr
        case PrereqAll(items=items) | PrereqAny(items=items):
            for item in items:
                yield from iter_prereq_courses(item)
        case _:
            return
