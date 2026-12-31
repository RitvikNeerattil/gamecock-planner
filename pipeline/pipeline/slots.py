"""What could fill a slot of a major map that names no course, as far as its wording tells.

A hint has two parts. ``filter`` is what the student may put there. ``assume`` is credit that a
plan may count for the slot by itself. That needs a name without a word left to explain, and no
note beside it that says more than the name.
"Music Elective" is clear. "Music Technology Elective" is for some MUSC courses only, and
"Risk Management Elective" has nothing to do with the subject called Management.
"""

from __future__ import annotations

import re
from typing import get_args

from gamecock.domain.base import number_of, subject_of
from gamecock.domain.requirements import Component, CoreOutcome, CourseFilter, SubjectRange

from pipeline.phrases import Reference

CORE = re.compile(r"carolin[ae] core|\bcc\b", re.I)
_OUTCOMES: tuple[CoreOutcome, ...] = get_args(CoreOutcome)
_ANY_COURSE = CourseFilter(ranges=(SubjectRange(),))
_UPPER = 300

# "Second Foreign Language or Approved Elective" takes any course.
_FREE = re.compile(r"(?:^|\bor ?|\dor )(?:approved )?electives?\b|\bof your choice\b", re.I)
# "Chinese language or Carolina Core Requirement" takes any Core course.
_OR_CORE = re.compile(r"(?:\b|\d)or (?:other |any )?(?:carolin[ae] core|cc)\b", re.I)
# Courses that the student chooses together with an advisor.
_ADVISED = re.compile(
    r"\bcognate|\bminor\b|\bsecond major\b|\bdirected coursework\b|\bprogram elective", re.I
)
_SCIENCE = re.compile(r"\b(?:life|physical|earth|laboratory) science", re.I)
_LISTED = {
    "courses-acceptable-social-science": r"social science|behavioral science",
    "courses-acceptable-fine-arts-humanities": r"humanities|fine arts",
}
_WITH_LAB = re.compile(r"\band lab\b", re.I)

# Words that leave no question open, by the kind of slot.
_PLAIN = r"courses?|electives?|major|additional|approved|other|any|or|and|requiremen\w*"
_CORE_WORDS = rf"carolin[ae] core|cc|{'|'.join(_OUTCOMES)}"
_LISTED_WORDS = r"social|behavioral|sciences?|humanities|fine arts"
_SCIENCE_WORDS = r"life|physical|earth|laboratory|sciences?"
_BESIDE = re.compile(r"/ concentration course", re.I)

# A subject is named at the start, after another one, or after a word that narrows it.
_BEFORE_A_NAME = (
    r"(?:^|\bor |\band |\bfrom |[/,&] ?"
    r"|\b(?:modern|contemporary|additional|approved|any|advanced|applied|chamber|experimental) )"
)
# The college has many departments for education, and EDUC is only one.
_TOO_WIDE = frozenset({"education"})


def _left(label: str, *known: str) -> str:
    """The words of a label that nothing here explains."""
    words = "|".join((*known, _PLAIN))
    rest = re.sub(rf"\b(?:{words})\b", " ", _BESIDE.sub("", label), flags=re.I)
    return re.sub(r"[^A-Za-z]+", " ", rest).strip()


def _subjects(label: str, reference: Reference) -> tuple[tuple[str, ...], str]:
    """The subjects a label names, by code or else by name, and the label without them."""
    codes = frozenset(reference.subjects.values())
    found = [code for code in re.findall(r"\b[A-Z]{4}\b", label) if code in codes]
    if found:
        return tuple(dict.fromkeys(found)), re.sub(rf"\b(?:{'|'.join(found)})\b", "#", label)
    for name, code in reference.subjects.items():  # Longest names first.
        named = re.compile(rf"({_BEFORE_A_NAME}){re.escape(name)}\b", re.I)
        if name not in _TOO_WIDE and named.search(label):
            found.append(code)
            label = named.sub(r"\1#", label)
    return tuple(dict.fromkeys(found)), label


def _core(label: str, reference: Reference) -> tuple[CourseFilter, bool]:
    named = tuple(area for area in _OUTCOMES if re.search(rf"\b{area}\b", label)) or _OUTCOMES
    if _OR_CORE.search(label):
        return CourseFilter(outcomes=named), True
    subjects, others = _subjects(label, reference)
    takes = CourseFilter(
        ranges=tuple(SubjectRange(subject=s) for s in subjects),
        outcomes=named,
        match="all" if subjects else "any",
        bundle_companions=_WITH_LAB.search(label) is not None,
    )
    # The filter covers a subject and a lab, and nothing else.
    explained = (_CORE_WORDS, "from", "lab") if subjects else (_CORE_WORDS,)
    return takes, not _left(others, *explained)


def _from(level: int, takes: CourseFilter) -> CourseFilter:
    """The courses of a list from one level up."""
    ranges = tuple(
        r.model_copy(update={"min_number": max(level, r.min_number)})
        for r in takes.ranges
        if r.max_number >= level
    )
    courses = tuple(c for c in takes.courses if (number_of(c) or 0) >= level)
    return takes.model_copy(update={"courses": courses, "ranges": ranges})


def hint(
    label: str,
    reference: Reference,
    *,
    component: Component = "major",
    area: CoreOutcome | None = None,
    level: int | None = None,
    noted: bool = False,
) -> tuple[CourseFilter | None, CourseFilter | None]:
    """``filter`` and ``assume`` for the label of a slot. ``area`` is the Core area printed
    beside it, ``level`` the lowest course number, and ``noted`` says that a note adds to it."""
    takes, assume = _hint(label, reference, component, area, level)
    return takes, None if noted else assume


def _hint(
    label: str,
    reference: Reference,
    component: Component,
    area: CoreOutcome | None,
    level: int | None,
) -> tuple[CourseFilter | None, CourseFilter | None]:
    core = component == "carolina_core"
    if _FREE.search(label):
        return _ANY_COURSE, _ANY_COURSE
    if _ADVISED.search(label):
        # An advisor approves a cognate or minor as a whole, so no single course is certain.
        return _from(level or 0, _ANY_COURSE), None
    if CORE.search(label):
        takes, sure = _core(label, reference)
        return takes, takes if sure else None
    lists = [
        found
        for path, found in reference.lists.items()
        for name, words in _LISTED.items()
        if name in path and re.search(words, label, re.I)
    ]
    if len(lists) == 1:
        # The list for fine arts and humanities does not say which is which.
        sure = not _left(label, _LISTED_WORDS) and not re.fullmatch(r"fine arts\b.*", label, re.I)
        takes = _from(level or 0, lists[0])
        return takes, takes if sure else None
    subjects, others = _subjects(label, reference)
    if subjects:
        rest = _left(others, "languages?", *(("level|above|higher",) if level else ()))
        if rest and re.search(r"\bor\b|[/,]", others):
            return None, None  # Another way to fill the slot is not a subject.
        spelled = not re.search(rf"\b(?:{'|'.join(subjects)})\b", label)
        lowest = level or SubjectRange().min_number
        if level and area == "GFL":
            area = None  # The Core area is for beginners, and a note gives this slot a level.
        takes = CourseFilter(
            ranges=tuple(SubjectRange(subject=s, min_number=lowest) for s in subjects),
            outcomes=(area,) if core and area else (),
            match="all" if core and area else "any",
        )
        assume = takes
        if component == "major" or re.search(r"\belectives?\b", label, re.I):
            # "CSCE Major Elective" is not for the first courses of the subject.
            upper = tuple(
                r.model_copy(update={"min_number": max(lowest, _UPPER)}) for r in takes.ranges
            )
            assume = takes.model_copy(update={"ranges": upper})
        # "Neuroscience Major Elective" is for the courses of the major, in any subject.
        by_major = spelled and re.search(r"\bmajor\b", label, re.I) is not None
        return None if by_major else takes, None if rest else assume
    if re.search(r"\blanguages?\b", label, re.I):
        plain = not _left(label, "foreign", "languages?", *(("level",) if level else ()))
        spoken = dict.fromkeys(subject_of(c) for some in reference.languages.values() for c in some)
        if not plain or (level and not spoken):
            return None, None
        if level:
            return CourseFilter(
                ranges=tuple(SubjectRange(subject=s, min_number=level) for s in spoken)
            ), None
        beginner = CourseFilter(outcomes=("GFL",))
        return beginner, beginner
    if _SCIENCE.search(label):
        science = CourseFilter(outcomes=("SCI",))
        sure = area is not None and not _left(label, _SCIENCE_WORDS)
        return science, science if sure else None
    if not core:
        return None, None
    takes = CourseFilter(outcomes=(area,) if area else _OUTCOMES)
    return takes, takes if area and not _left(label) else None
