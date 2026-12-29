"""Shared primitives for every domain model."""

from __future__ import annotations

import re
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

COURSE_CODE_PATTERN = r"^[A-Z]{4} [A-Z]?\d{3}[A-Z]{0,2}$"

CourseCode = Annotated[str, StringConstraints(pattern=COURSE_CODE_PATTERN)]
CatalogYear = Annotated[str, StringConstraints(pattern=r"^20\d{2}-20\d{2}$")]
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(?:[-.][a-z0-9]+)*$")]
Hours = Annotated[float, Field(ge=0, le=200)]

_NUMBER = re.compile(r"\d{3}")


class Model(BaseModel):
    """Base model: unknown fields are errors, so data typos cannot pass silently."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class HourRange(Model):
    min: Hours
    max: Hours

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.min > self.max:
            raise ValueError(f"min hours {self.min} exceeds max hours {self.max}")
        return self


def subject_of(code: str) -> str:
    return code.split(" ", 1)[0]


def number_of(code: str) -> int | None:
    """Numeric part of a course code: ``MATH 344L`` gives ``344``.

    None for transfer credit without a USC equivalent, such as ``MATH 1XX``.
    """
    match = _NUMBER.search(code)
    return int(match.group()) if match else None
