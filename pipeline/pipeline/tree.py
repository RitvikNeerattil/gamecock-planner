"""Turn the outline of a requirements page into a domain requirement tree.

The rule throughout is that a requirement is either read in full or handed to an advisor.
Nothing is dropped silently, and an unread choice never turns into a list of required
courses.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from typing import get_args

from gamecock.domain.base import HourRange, Model
from gamecock.domain.grades import GRADE_POINTS, MinGrade
from gamecock.domain.requirements import (
    AllNode,
    AnyNode,
    AttestNode,
    Component,
    CoreOutcome,
    CountNode,
    CourseFilter,
    CourseNode,
    CreditsNode,
    ManualNode,
    RequirementNode,
    SubjectRange,
    iter_nodes,
    referenced_courses,
)

from pipeline.discover import slug
from pipeline.facts import COURSE_PATTERN, GRADE, course_codes, outcomes_in, printed_hours
from pipeline.pages import BACKGROUND, SEMESTERS, Group, Row
from pipeline.phrases import (
    HANDLED,
    SHARING,
    WORDS,
    Placement,
    Quantity,
    Reference,
    barred_courses,
    counted_range,
    language_levels,
    must_include,
    onward,
    placement,
    prose,
    row_rule,
    selection,
    sentences,
    shared_components,
    topic,
    without_asides,
)

HISTORY_PATH = "/undergraduate/arts-sciences/history-requirement/"
_MIN_GRADE = re.compile(
    r"(?:grade of\s+(?:a\s+)?[\"\u201c\u2018']?([ABCD]\+?)[\"\u201d\u2019']?\s+or\s+"
    r"(?:better|higher|above)|"
    r"([ABCD]\+?)\s+or\s+(?:better|higher)\s+(?:grade|required)|"
    r"minimum (?:grade|course grade) of (?:a\s+)?[\"\u201c\u2018']?([ABCD]\+?)(?![\w.])|"
    r"\bwith an? ([ABCD]\+?)\s+or\s+(?:better|higher|above))",
    re.I,
)
# "(C+ or higher for Dance Education K-12 Certification major courses)": one part asks for more.
_PART_GRADE = re.compile(
    r"\(\s*([ABCD]\+?) or (?:higher|better) for ([^()]+?)(?: major)? courses?\s*\)", re.I
)
_EXEMPT = re.compile(r"\(transfer students are not required to take this course\)", re.I)
_REPEATS = re.compile(r"additional semesters? of .+", re.I)
_FOR_CORE = re.compile(r"\bto fulfill a carolina core requirement\b", re.I)
_ANY_IN_AREA = re.compile(
    r"\bany (?:one|two|three) (CC-[A-Z]{3}) courses? fulfills?\b.*\brecommended\b", re.I
)
# Tracks that a student may add but does not need, such as graduation with distinction.
_EXTRA = re.compile(r"distinction|\bhonors\b|intensive major|exchange program", re.I)
_SECOND_AREA = re.compile(r"^(?:\d+\.\s*)?(?:optional\s+)?(?:cognate|minor|second major)\b", re.I)
_ELECTIVES = re.compile(r"^(?:\d+\.\s*)?(?:(?:free|general|unrestricted)\s+)?electives?\b", re.I)
_FREE = re.compile(
    r"any course in the university|as needed to meet (?:the )?(?:minimum|\d+)|"
    r"hours of electives, depending on|number of electives depends|"
    r"degree[- ]applicable credits|number of elective hours|"
    r"minimum degree requirements must equal|(?:free|unrestricted|general) electives?\b",
    re.I,
)
_PATHS = re.compile(r"\b(?:concentrations?|tracks?|emphas[ie]s|specializations?|options?)\b", re.I)
_EVERYTHING = re.compile(
    r"\b(?:all of the following|take all|each of the following|"
    r"complete the following|the following (?:\w+ ){0,2}courses?\b.*\brequired)\b|"
    r"\bfollowing courses must be\b|\bfollowing courses are required\b",
    re.I,
)
_CHOOSE = re.compile(
    r"\b(?:select|choose|chosen|selected)\b|\bone of\b|\bfrom(?: among)? the\b|\bfrom:?$|"
    r"\boptions?\b:?$|\bfollowing:$|^(?:one|two|three|four|five|six)\b",
    re.I,
)


_LISTED = re.compile(r"\b(?:following|below)\b|:$", re.I)
_PLACE = re.compile(r"(?:specialization|concentration) [A-Z\d]", re.I)
_BANNED = re.compile(r"\b(?:cannot|(?:can|may|must|will|do|does) not)\b[^.]*:$", re.I)
_INTRODUCTION = re.compile(r"[\w -]+ credit hours\b[^.:]* as follows:", re.I)
_PREAMBLE = re.compile(r"in order to\b", re.I)
_OPTIONAL_PATH = re.compile(
    r"\b(?:students|majors) may (?:choose to complete|pursue|complete|elect to complete)\b", re.I
)


# "Fulfilled through ENGL 102, an overlay course" tells how, and adds nothing to the area.
_OVERLAID = re.compile(r"(?:may be )?fulfilled (?:through|by)\b.*\boverlay\b", re.I)
_LABS = re.compile(r"\b(?:include|including)\s+(an?|one|two)\s+lab", re.I)
_CORE_FILLER = re.compile(
    r"\bCC-[A-Z]{3}\b|carolina core|\b(?:select|choose|complete|take|or|an?|any|all|one|two|three|"
    r"\d|additional|approved|overlay|stand-alone|courses?|laborator(?:y|ies)|lab|labs|science|credits?|"
    r"hours?|elective|electives|fine|arts|the|from|list|of|must|include|including|both|with|and|"
    r"SCI|ARP|CMW|GSS|GHS|AIU|CMS|INF|VSR|GFL|\(s\)|s)\b|[^\w]",
    re.I,
)


class FootnoteReference(Model):
    node_id: str
    marks: tuple[str, ...]


class PublishedHours(Model):
    label: str
    hours: HourRange
    node_id: str | None = None
    component: Component | None = None
    subtotal: bool = False


@dataclass
class Notes:
    """What the prose of one group asks for beyond its courses."""

    rules: list[str] = field(default_factory=list)
    permissions: bool = False
    grade: MinGrade | None = None
    placements: list[Placement] = field(default_factory=list)


def short_label(value: str, default: str = "Published requirement") -> str:
    clean = re.sub(r"^\d+\.\s*", "", value).rstrip(" :")
    clean = re.sub(r"\s*\([^)]*(?:hours?|credits?)\*?\)\s*", " ", clean, flags=re.I).strip()
    clean = re.sub(r"\s*\(\d+(?:\s*-\s*\d+)?\)$", "", clean)
    plain = re.sub(r"\b(?:[A-Z]\.)+", "", clean)
    if len(clean) > 95 or len(clean.split()) > 14 or re.search(r"[.!?;]\s", plain):
        return default
    return clean or default


def printed_grade(raw: str) -> MinGrade | None:
    match = _MIN_GRADE.search(raw)
    if match is None:
        return None
    return GRADE.validate_python(next(part for part in match.groups() if part).upper())


def grade_rule(raw: str) -> MinGrade | None:
    """A minimum grade for a whole block. One that names courses is not about the block."""
    if re.match(r"\s*(?:if|when|unless)\b", raw, re.I) or course_codes(raw):
        return None
    if re.search(r"\b(?:gpa|average|either|repeat\w*|proficiency)\b", raw, re.I):
        return None
    return printed_grade(_PART_GRADE.sub(" ", raw))


def strictest(*grades: MinGrade | None) -> MinGrade | None:
    return max((g for g in grades if g), key=GRADE_POINTS.__getitem__, default=None)


def component_of(label: str, default: Component) -> Component:
    lower = label.casefold()
    for needle, component in (
        ("carolina core", "carolina_core"),
        ("college requirement", "college"),
        ("program requirement", "program"),
        ("major", "major"),
        ("minor", "minor"),
        ("concentration", "major"),
    ):
        if needle in lower:
            return component  # type: ignore[return-value]
    return default


def _pooled(nodes: Iterable[RequirementNode], *, together: bool) -> CourseFilter | None:
    """One filter for all options, when counting them in a pool loses nothing.

    ``together`` admits courses printed as a pair, which is right for hours but not for a
    number of courses.
    """
    courses: set[str] = set()
    ranges: list[SubjectRange] = []
    others: list[CourseFilter] = []
    for node in nodes:
        for leaf in iter_nodes(node):
            if leaf.min_grade or leaf.co_satisfy or leaf.optional or leaf.fallback:
                return None
            if isinstance(leaf, CourseNode):
                courses.add(leaf.course)
            elif isinstance(leaf, AnyNode):
                if leaf.n != 1:
                    return None
            elif isinstance(leaf, AllNode):
                if not together:
                    return None
            elif isinstance(leaf, CountNode) and leaf.n == 1:
                f = leaf.filter
                if f.outcomes or f.course_hours or f.exclude_courses or f.exclude_ranges:
                    others.append(f)
                else:
                    courses.update(f.courses)
                    ranges.extend(f.ranges)
            else:
                return None
    if others:
        return others[0] if len(others) == 1 and not courses and not ranges else None
    if not courses and not ranges:
        return None
    return CourseFilter(courses=tuple(sorted(courses)), ranges=tuple(dict.fromkeys(ranges)))


class Tree:
    def __init__(
        self,
        footnotes: dict[str, str],
        *,
        kind: Component = "major",
        reference: Reference | None = None,
        total: HourRange | None = None,
    ) -> None:
        self.footnotes = footnotes
        self.kind = kind
        self.reference = reference or Reference()
        self.total = total
        self.references: list[FootnoteReference] = []
        self.totals: list[PublishedHours] = []
        self.ids: dict[str, int] = {}
        self.substitution_filter: CourseFilter | None = None
        self.notes = Notes()
        self.language: AnyNode | None = None
        self.sharing: set[Component] = set()
        self.barred: set[str] = set()
        """Courses that a minor does not accept anywhere."""
        self.cited: set[str] = set()
        """Paths of the reference lists that some requirement uses."""
        self.set_aside = 0
        """Printed notes read as advice, which add no rule."""
        self.conditions: set[str] = set()
        """Items for conditions on other blocks, which ask for no hours themselves."""
        self.part_grades = [
            (name.casefold(), GRADE.validate_python(grade.upper()))
            for raw in footnotes.values()
            for grade, name in _PART_GRADE.findall(raw)
        ]
        self.part_grade: MinGrade | None = None
        """The grade of the part being read, when a footnote asks more of it than of the rest."""
        self.part_courses: set[tuple[str, str, MinGrade]] = set()
        """Every course printed in such a part, also in a list an advisor has to read."""
        self.placements: dict[str, Placement] = {}
        """What replaces courses that a student placed out of, by the item that says so."""
        self.integrative: set[str] = set()
        """Courses the page itself lists for the Carolina Core integrative requirement."""
        self._seen_marks: set[str] = set()
        self._filled = False

    # Small builders

    def node_id(self, label: str) -> str:
        identifier = slug(label) or "requirement"
        count = self.ids.get(identifier, 0) + 1
        self.ids[identifier] = count
        return identifier if count == 1 else f"{identifier}.{count}"

    def footnote_grade(self, row: Row) -> MinGrade | None:
        return strictest(*(grade_rule(self.footnotes.get(ref, "")) for ref in row.refs))

    def grade(self, row: Row) -> MinGrade | None:
        own = strictest(printed_grade(row.detail), self.footnote_grade(row))
        return strictest(own, self.part_grade) if own else None

    def manual(self, label: str, reason: str, *, hours: HourRange | None = None) -> ManualNode:
        return ManualNode(id=self.node_id(label), label=label, reason=reason, hours=hours)

    def course(self, code: str, grade: MinGrade | None = None, **more: bool) -> CourseNode:
        return CourseNode(id=self.node_id(code), label=code, course=code, min_grade=grade, **more)

    # Prose

    def read_prose(self, raw: str, *, one_row: bool = False) -> None:
        """File each sentence of a note under what it asks of the student.

        The minimum grade in a footnote of ``one_row`` is not one for the block around it.
        """
        for sentence in sentences(_PART_GRADE.sub(" ", raw)):
            if HANDLED.search(sentence):
                continue
            if grade := grade_rule(sentence):
                self.notes.grade = self.notes.grade if one_row else grade
                continue
            if swap := placement(sentence):
                self.notes.placements.append(swap)
                continue
            if self.kind == "minor" and (barred := barred_courses(sentence)):
                self.barred.update(barred)
                continue
            if SHARING.search(sentence):
                found = shared_components(sentence, self.kind)
                if found is None:
                    self.notes.rules.append("Limit on sharing courses")
                else:
                    self.sharing |= found
                continue
            verdict = prose(sentence, self.total.min if self.total else None)
            if verdict == "rule":
                self.notes.rules.append(topic(sentence))
            elif verdict == "permission":
                self.notes.permissions = True
            else:
                self.set_aside += 1

    def footnote(
        self, row: Row, identifier: str, *, one_row: bool = False
    ) -> list[RequirementNode]:
        """Conditions from the row's footnotes. Each footnote is handled once per program."""
        if row.refs:
            self.references.append(FootnoteReference(node_id=identifier, marks=row.refs))
        added: list[RequirementNode] = []
        for mark in row.refs:
            if mark in self._seen_marks:
                continue
            self._seen_marks.add(mark)
            raw = self.footnotes.get(mark)
            if raw is None:
                self.notes.rules.append("Published condition")
            elif "overlay" in raw.casefold():
                continue
            elif node := self.included(raw):
                added.append(node)
            else:
                self.read_prose(raw, one_row=one_row)
        return added

    def flush(self, before: Notes) -> list[RequirementNode]:
        """Advisor items for the notes gathered since ``before`` was put aside."""
        notes, self.notes = self.notes, before
        nodes: list[RequirementNode] = [
            self.manual(label, "The bulletin sets a condition here that an advisor must check.")
            for label in dict.fromkeys(notes.rules)
        ]
        for swap in dict.fromkeys(notes.placements):
            rule = self.manual(
                "Course substitution",
                "The bulletin says what replaces a course that you placed out of. "
                "Ask your advisor.",
            )
            self.placements[rule.id] = swap
            nodes.append(rule)
        self.conditions.update(node.id for node in nodes)
        if notes.permissions:
            allowed = self.manual(
                "Approved alternatives", "The bulletin allows exceptions that need approval."
            )
            nodes.append(allowed.model_copy(update={"optional": True}))
        return nodes

    def included(self, raw: str) -> CountNode | None:
        """``must include at least one of the following courses``, reusing other blocks."""
        found = must_include(raw)
        if found is None:
            return None
        amount, codes = found
        if re.search(r"carolina core integrative", raw, re.I):
            self.integrative.update(codes)
        return CountNode(
            id=self.node_id("must-include"),
            label="Courses the selection must include",
            n=amount,
            applied_in="major" if self.kind == "major" else "minor",
            filter=CourseFilter(courses=codes),
            co_satisfy=True,
        )

    # Rows

    def course_row(self, row: Row) -> RequirementNode:
        grade = self.grade(row)
        co_satisfy = "overlay with" in row.detail.casefold()
        choices: tuple[RequirementNode, ...] = tuple(
            self.course(code, grade, co_satisfy=co_satisfy) for code in row.codes
        )
        label = " or ".join(row.codes)
        exceptions = onward(row.detail)
        if exceptions is not None and len(row.codes) == 1 and not row.also:
            subject, number = row.codes[0].split()
            later = SubjectRange(subject=subject, min_number=int(number[:3]))
            return CountNode(
                id=self.node_id(label + " or higher"),
                label=f"{label} or higher",
                n=1,
                hours=row.hours,
                min_grade=grade,
                filter=CourseFilter(ranges=(later,), exclude_courses=exceptions),
            )
        if _EXEMPT.search(row.detail) and len(choices) == 1:
            return AnyNode(
                id=self.node_id(label + " or transfer"),
                label=f"{label}, unless you entered as a transfer student",
                hours=row.hours,
                children=(
                    *choices,
                    AttestNode(
                        id=self.node_id("transfer-student"),
                        label="Transfer student",
                        prompt="Did you enter the University as a transfer student? "
                        f"Then {label} is not required.",
                    ),
                ),
            )
        asks = row_rule(row.detail)
        if asks == "rule":
            self.notes.rules.append(f"Condition on {label}")
        self.notes.permissions = self.notes.permissions or asks == "permission"
        body: RequirementNode = (
            choices[0]
            if len(choices) == 1
            else AnyNode(id=self.node_id(label), label=label, children=choices)
        )
        if row.also:
            label = " and ".join((label, *row.also))
            others = (self.course(code, grade, co_satisfy=co_satisfy) for code in row.also)
            body = AllNode(id=self.node_id(label), label=label, children=(body, *others))
        return body.model_copy(update={"hours": row.hours})

    def language_paths(self, raw: str, hours: HourRange | None) -> AnyNode | None:
        match = re.search(
            r"score (\w+) or better on (?:the )?foreign language placement test;? or "
            r"complete the (\d{3}) and (\d{3}) courses in (.+?);? or complete the "
            r"(\d{3}) course in another foreign language",
            raw,
            re.I,
        )
        if match is None:
            return None
        subjects = tuple(re.findall(r"\b[A-Z]{4}\b", match[4]))
        if not subjects:
            return None
        paths: list[RequirementNode] = [
            AttestNode(
                id=self.node_id("language-placement"),
                label="Language placement",
                prompt=f"Did you score at least {match[1]} on the foreign language placement test?",
            )
        ]
        for subject in subjects:
            courses = tuple(self.course(f"{subject} {number}") for number in match.group(2, 3))
            paths.append(
                AllNode(
                    id=self.node_id(f"{subject} sequence"),
                    label=f"{subject} sequence",
                    children=courses,
                )
            )
        level = int(match[5])
        paths.append(
            CountNode(
                id=self.node_id("other-language"),
                label="Another language",
                n=1,
                filter=CourseFilter(
                    ranges=(SubjectRange(min_number=level, max_number=level),),
                    outcomes=("GFL",),
                    match="all",
                    exclude_ranges=tuple(
                        SubjectRange(subject=s, min_number=level, max_number=level)
                        for s in subjects
                    ),
                ),
            )
        )
        return AnyNode(
            id=self.node_id("foreign-language-path"),
            label="Foreign language pathway",
            hours=hours,
            children=tuple(paths),
        )

    def proficiency(
        self,
        level: int,
        hours: HourRange | None,
        *,
        co_satisfy: bool = False,
        without: frozenset[str] = frozenset(),
    ) -> RequirementNode | None:
        """Finish the course of this level or a later one, or show proficiency by a test."""
        accepted = sorted(
            {
                code
                for number, codes in self.reference.languages.items()
                if number >= level
                for code in codes
                if code[:4] not in without
            }
        )
        if not accepted:
            return None
        return AnyNode(
            id=self.node_id("foreign-language-path"),
            label="Foreign language proficiency",
            hours=hours,
            co_satisfy=co_satisfy,
            children=(
                AttestNode(
                    id=self.node_id("language-placement"),
                    label="Language placement",
                    prompt="Did a placement or exit test show the language level your "
                    "program asks for?",
                ),
                CountNode(
                    id=self.node_id("language-course"),
                    label=f"Language course {level} or later",
                    n=1,
                    co_satisfy=co_satisfy,
                    filter=CourseFilter(courses=tuple(accepted)),
                ),
            ),
        )

    def excepted(self, raw: str) -> frozenset[str]:
        """Languages a program does not accept: ``(except Latin or Ancient Greek)``."""
        match = re.search(r"\bexcept\s+([^).;]+)", raw, re.I)
        if match is None:
            return frozenset()
        words = set(re.findall(r"[a-z]{4,}", match[1].casefold())) - {"ancient", "modern"}
        return frozenset(
            code
            for name, code in self.reference.subjects.items()
            if words & set(re.findall(r"[a-z]{4,}", name))
        )

    def core_rule(
        self, label: str, hours: HourRange | None, group: Group, *, option: bool = False
    ) -> RequirementNode | None:
        outcome = self.core_area(label, group)
        if option and re.fullmatch(
            r"(?:or\s+)?(?:any\s+)?CC-[A-Z]{3}\s+(?:approved\s+)?courses?(?:\(s\))?", label, re.I
        ):
            return CountNode(
                id=self.node_id("core-" + outcome[0]),
                label="Core " + outcome[0],
                n=1,
                filter=CourseFilter(outcomes=outcome),
            )
        if not outcome:
            return None
        if hours is None:
            return self.core_courses(label, outcome)
        lower = label.casefold()
        if outcome == ("GFL",) and hours.min == 0:
            levels = [n for row in group.rows() for n in language_levels(row.label)]
            said = " ".join(row.label for row in group.rows())
            return self.proficiency(min(levels, default=110), hours, without=self.excepted(said))
        accepted = self.core_filter(label, outcome)
        if hours.min == 0:
            # The course may overlap another Core area, so it can add no hours of its own.
            return CountNode(
                id=self.node_id("core-" + outcome[0]),
                label="Core " + outcome[0],
                n=1,
                filter=accepted,
            )
        course_hours = re.search(r"\b(\d+)[- ]credit", label, re.I)
        if course_hours and ("laboratory" in lower or "cc-sci" in lower):
            credits = int(course_hours[1])
            if hours.min == hours.max and hours.min % credits == 0:
                return CountNode(
                    id=self.node_id("lab-science"),
                    label="Laboratory science",
                    n=int(hours.min / credits),
                    hours=hours,
                    filter=accepted.model_copy(
                        update={
                            "bundle_companions": True,
                            "course_hours": HourRange(min=credits, max=credits),
                        }
                    ),
                )
        credits_node = CreditsNode(
            id=self.node_id("core-" + outcome[0]),
            label="Core " + outcome[0],
            hours=hours,
            required_hours=hours.min,
            filter=accepted,
        )
        labs = _LABS.search(label)
        if labs is None:
            return credits_node
        if re.search(r"\btwo\b(?! lab)", label[: labs.start()], re.I):
            return self.lab_pair(outcome[0], WORDS.get(labs[1].casefold(), 1), hours, accepted)
        return AllNode(
            id=self.node_id("core-with-lab"),
            label=f"Core {outcome[0]} with a laboratory",
            hours=hours,
            children=(
                credits_node,
                CountNode(
                    id=self.node_id("lab-science"),
                    label="Laboratory science",
                    n=WORDS.get(labs[1].casefold(), 1),
                    co_satisfy=True,
                    filter=accepted.model_copy(
                        update={
                            "bundle_companions": True,
                            "course_hours": HourRange(min=4, max=4),
                        }
                    ),
                ),
            ),
        )

    def lab_pair(
        self, area: CoreOutcome, labs: int, hours: HourRange, accepted: CourseFilter
    ) -> AllNode:
        """ "Two courses, including one laboratory course". Hours alone would let four small
        entries pass for two courses."""

        def part(label: str, amount: int, least: float) -> CountNode:
            size = {"bundle_companions": True, "course_hours": HourRange(min=least, max=4)}
            return CountNode(
                id=self.node_id(label),
                label=label,
                n=amount,
                filter=accepted.model_copy(update=size),
            )

        parts = [part("Laboratory science", labs, 4)]
        if labs < 2:
            parts.append(part(f"Core {area}", 2 - labs, 3))
        return AllNode(
            id=self.node_id("core-with-lab"),
            label=f"Core {area} with a laboratory",
            hours=hours,
            children=tuple(parts),
        )

    def core_courses(self, label: str, outcome: tuple[CoreOutcome, ...]) -> CountNode | None:
        """A Core area printed without hours, as in ``CC-AIU course(s)``."""
        if "CC-" not in label:
            return None
        amount = re.search(rf"\b({'|'.join(WORDS)})\b", label, re.I)
        course_hours = re.search(r"\b(\d+)[- ]credit", label, re.I)
        accepted = self.core_filter(label, outcome)
        if course_hours:
            credits = int(course_hours[1])
            limits = {
                "bundle_companions": True,
                "course_hours": HourRange(min=credits, max=credits),
            }
            accepted = accepted.model_copy(update=limits)
        return CountNode(
            id=self.node_id("core-" + outcome[0]),
            label="Core " + outcome[0],
            n=WORDS[amount[1].casefold()] if amount else 1,
            filter=accepted,
        )

    @staticmethod
    def core_area(label: str, group: Group) -> tuple[CoreOutcome, ...]:
        """The one Core area a row asks for, or nothing when it only mentions some."""
        own = outcomes_in(group.row.label)
        named = outcomes_in(" ".join(re.findall(r"\bCC-[A-Z]{3}\b", label)))
        if named:
            return named if len(named) == 1 else ()
        if _OVERLAID.match(label):
            return own if len(own) == 1 else ()
        if course_codes(label) or re.search(r"\bmust\b|\bconcentration\b", label, re.I):
            return ()
        found = outcomes_in(label)
        if len(found) != 1 or (own and found != own):
            return ()
        return found if own or "carolina core" in label.casefold() else ()

    def core_filter(self, label: str, outcome: tuple[CoreOutcome, ...]) -> CourseFilter:
        """Courses of a Core area, with the limits the row prints beside it."""
        within: tuple[SubjectRange, ...] = ()
        without: list[SubjectRange] = []
        rest = "" if _OVERLAID.match(label) else re.sub(r"\([^)]*recommend[^)]*\)", " ", label)
        also: tuple[str, ...] = ()
        if match := re.match(r"(.*\d.*)\bor any (?=CC-)", rest):
            also = course_codes(match[1])
            rest = re.sub(COURSE_PATTERN, " ", rest)
        subjects = self.reference.subjects
        for match in re.finditer(r"\bnon-(\w+)|\bother than ([A-Z]{4})\b", rest):
            code = match[2] or subjects.get(match[1].casefold())
            if code is None and match[1].casefold() == "music":
                code = "MUSC"
            if code:
                without.append(SubjectRange(subject=code))
                rest = rest.replace(match[0], " ")
        lowest = 101
        if match := re.search(r"\b(\d00)-level or above\b", rest):
            lowest = int(match[1])
            rest = rest.replace(match[0], " ")
        named = re.findall(r"\b([A-Z]{4})\b", rest)
        if named or lowest > 101:
            within = tuple(
                SubjectRange(subject=code, min_number=lowest) for code in named or [None]
            )
            rest = re.sub(r"\bfrom\b.*\([A-Z]{4}\)", " ", rest)
        if _CORE_FILLER.sub(" ", rest).strip():
            self.notes.rules.append("Limit on the selection")
        return CourseFilter(
            courses=also,
            outcomes=outcome,
            ranges=within,
            match="all" if within else "any",
            exclude_ranges=tuple(without),
        )

    def free_electives(self, hours: HourRange | None) -> RequirementNode:
        if self._filled:
            return self.manual("More electives", "The bulletin lists electives twice.", hours=hours)
        self._filled = True
        return CreditsNode(
            id=self.node_id("free-electives"),
            label="Free electives",
            hours=hours,
            required_hours=hours.min if hours else 0,
            component="elective",
            fill_to_total=True,
            filter=CourseFilter(ranges=(SubjectRange(),)),
        )

    def note_row(self, row: Row, group: Group, *, option: bool = False) -> RequirementNode | None:
        """A row that names no single course. ``None`` when it adds no requirement."""
        label = row.label
        lower = label.casefold()
        hours = row.hours or (None if option else self.block_hours(group, row))
        if core := self.core_rule(label, hours, group, option=option):
            return core
        if "122-level proficiency" in lower and (
            node := self.proficiency(122, row.hours, co_satisfy=True)
        ):
            return node
        if row.link in self.reference.lists and hours is not None:
            self.cited.add(row.link)
            title = short_label(label, "Approved courses")
            return CreditsNode(
                id=self.node_id(title),
                label=title,
                hours=hours,
                required_hours=hours.min,
                filter=self.reference.lists[row.link],
            )
        if row.hours is not None and _FREE.search(label):
            for sentence in sentences(label):
                if not _FREE.search(sentence):
                    self.read_prose(sentence)
            return self.free_electives(row.hours)
        if including := self.included(label):
            return including
        if self.about_language(row, group):
            return None
        found = counted_range(label, self.reference.subjects)
        if found and (rule := self.range_rule(*found, hours, option=option)):
            return rule
        if hours is not None or option:
            if hours is not None and hours.max == 0:
                return None
            title = short_label(label, "Catalog rule")
            if len(title.split()) > 8:
                title = "Catalog rule"
            return self.manual(
                title,
                "Published selection or condition requires advisor review.",
                hours=hours,
            )
        title_like = len(label.split()) <= 6 and not re.search(
            r"\d|\b(?:must|may|only|not|no|cannot|any|additional|select|choose|"
            r"semesters?)\b",
            label,
            re.I,
        )
        if not title_like:
            self.read_prose(label)
        return None

    @staticmethod
    def about_language(row: Row, group: Group) -> bool:
        """Prose that explains the proficiency rule we already build from its course row."""
        if not re.search(r"language|proficiency test|failing to do so", row.label, re.I):
            return False
        if re.search(r"\bnot\b.*\bsign\b", row.label, re.I):
            return True  # Sign language is never on the list of accepted courses.
        return any(
            outcomes_in(other.label) == ("GFL",) or "122-level" in other.label.casefold()
            for other in group.rows()
            if other is not row
        )

    @staticmethod
    def block_hours(group: Group, row: Row, options: Sequence[Row] = ()) -> HourRange | None:
        """The hours printed for a block, when this row is the only thing in it."""
        for entry in group.entries:
            if entry is row or any(entry is option for option in options):
                continue
            if isinstance(entry, Group) or entry.codes or entry.hours:
                return None
            if grade_rule(entry.label) or _OPTIONAL_PATH.search(entry.label):
                continue
            if outcomes_in(row.label) and "CC-" not in entry.label:
                continue  # Prose beside a Core rule explains it.
            if prose(entry.label) == "rule":
                return None
            if outcomes_in(entry.label) or _CHOOSE.search(entry.label):
                return None
        return group.row.hours or printed_hours(group.row.label)

    def range_rule(
        self,
        amount: Quantity | None,
        selector: CourseFilter,
        hours: HourRange | None,
        *,
        option: bool,
    ) -> RequirementNode | None:
        title = "Subject electives"
        if amount is None and hours is not None and hours.min > 0:
            amount = Quantity(int(hours.min), int(hours.max), courses=False)
        if amount is None:
            if not option:
                return None
            amount = Quantity(1, 1, courses=True)
        if amount.courses:
            return CountNode(
                id=self.node_id(title), label=title, n=amount.amount, hours=hours, filter=selector
            )
        return CreditsNode(
            id=self.node_id(title),
            label=title,
            hours=hours or HourRange(min=amount.amount, max=amount.most),
            required_hours=amount.amount,
            filter=selector,
        )

    # Choices

    def take_options(
        self, entries: Sequence[Group | Row], start: int, head: Row
    ) -> tuple[list[Row], int]:
        """The rows a choice covers: the indented ones after it, or else plain course rows."""
        rows: list[Row] = []
        for entry in entries[start:]:
            if not isinstance(entry, Row):
                break
            rows.append(entry)
        indented = [i for i, row in enumerate(rows) if row.depth > head.depth]
        # A rule with hours of its own beside a choice with hours is the next requirement.
        first = rows[0] if rows else head
        apart = not first.codes and first.hours is not None and head.hours is not None
        if indented and (indented[0] == 0 or (indented[0] == 1 and not apart)):
            end = indented[0]
            while end < len(rows) and (rows[end].depth > head.depth or rows[end].alternative):
                end += 1
            return rows[:end], start + end
        end = 0
        while end < len(rows) and self.plain_option(rows[end], head):
            end += 1
        return rows[:end], start + end

    def plain_option(self, row: Row, head: Row) -> bool:
        if row.depth < head.depth or _CHOOSE.search(row.label):
            return False
        # A row with hours of its own beside a choice with hours is a separate requirement.
        separate = row.hours is not None and head.hours is not None
        return not separate and (
            bool(row.codes)
            or "not taken as" in row.label.casefold()
            or _REPEATS.fullmatch(row.label) is not None
            or counted_range(row.label, self.reference.subjects) is not None
        )

    def choose(
        self, parent: Group, row: Row, amount: Quantity | None, options: list[Row]
    ) -> RequirementNode:
        if (
            (labs := _LABS.search(row.label))
            and len(options) == 1
            and re.fullmatch(r"CC-[A-Z]{3} courses?(?:\(s\))?", options[0].label)
            and amount
            and amount.courses
            and (
                core := self.core_rule(
                    f"{'two ' if amount.amount == 2 else ''}{options[0].label}, {labs[0]}",
                    row.hours,
                    parent,
                )
            )
        ):
            # "Two of the following, including one laboratory course", from one Core area.
            return core
        repeats = [r for r in options if _REPEATS.fullmatch(r.label)]
        if repeats and len(repeats) < len(options):
            # Credit for one course counts once here, so an advisor adds up more semesters of it.
            first = self.choose(parent, row, amount, [r for r in options if r not in repeats])
            again = self.manual(
                repeats[0].label[:80],
                "The bulletin accepts more semesters of this course. An advisor counts them.",
                hours=first.hours,
            )
            return AnyNode(
                id=self.node_id("options-or-repeats"),
                label=first.label,
                hours=first.hours,
                children=(first, again),
            )
        conditioned = [r for r in options if "not taken as" in r.label.casefold()]
        plain = [r for r in options if r not in conditioned]
        if any(re.search(r"\bapprov", r.label, re.I) and not r.codes for r in plain):
            # "Or another course as approved" widens the choice, and an advisor decides it.
            plain = [r for r in plain if r.codes or not re.search(r"\bapprov", r.label, re.I)]
            self.notes.permissions = True
        nodes = self.children(Group(Row(parent.row.label), list(plain)), self.kind, option=True)
        title = (
            "Elective options" if "elective" in parent.row.label.casefold() else ("Course options")
        )
        hours = row.hours or self.block_hours(parent, row, options) or printed_hours(row.label)

        def refused() -> ManualNode:
            return self.manual(
                title, "Choice count or filters require advisor review.", hours=hours
            )

        if amount is not None:
            for remark in without_asides(row.label)[1]:
                self.read_prose(remark)
        if amount is None or not nodes:
            return refused()
        if conditioned:
            pool = _pooled(nodes, together=True)
            named = {code for r in conditioned for code in course_codes(r.label)}
            if pool is None or pool.ranges or not amount.courses:
                return refused()
            self.substitution_filter = CourseFilter(courses=tuple(sorted({*pool.courses, *named})))
            for rule in conditioned:
                for part in re.split(r"\s*(?:,|\bor\b)\s*", rule.label, flags=re.I):
                    if codes := course_codes(part):
                        nodes.append(self.course_row(Row(label=" or ".join(codes), codes=codes)))
            by_options: dict[frozenset[str], RequirementNode] = {}
            for node in nodes:
                by_options.setdefault(frozenset(referenced_courses(node)), node)
            nodes = list(by_options.values())
        if not amount.courses:
            pool = _pooled(nodes, together=True)
            if pool is None:
                return refused()
            known = [self.reference.hours.get(code) for code in pool.courses]
            if not (pool.ranges or pool.outcomes or None in known) and amount.amount > sum(
                size.max for size in known if size
            ):
                return self.manual(
                    title,
                    "These courses reach the hours only when repeated. An advisor counts them.",
                    hours=hours,
                )
            return CreditsNode(
                id=self.node_id(title),
                label=title,
                required_hours=amount.amount,
                hours=row.hours or HourRange(min=amount.amount, max=amount.most),
                filter=pool,
            )
        ranged = any(isinstance(n, CountNode | CreditsNode) for n in nodes)
        if ranged and amount.amount > 1:
            pool = _pooled(nodes, together=False)
            if pool is None:
                return refused()
            return CountNode(
                id=self.node_id(title), label=title, n=amount.amount, hours=hours, filter=pool
            )
        if amount.amount > len(nodes):
            return refused()
        return AnyNode(
            id=self.node_id(title),
            label=title,
            n=amount.amount,
            hours=hours,
            children=tuple(nodes),
            note="Count only courses unused in the core." if conditioned else None,
        )

    # Groups

    @staticmethod
    def regroup(entries: Sequence[Group | Row]) -> list[Group | Row]:
        """Put a path back beside the others. One page prints its last specialization at the
        level of the heading that holds them."""
        result: list[Group | Row] = []
        for entry in entries:
            above = result[-1] if result else None
            if (
                isinstance(entry, Group)
                and isinstance(above, Group)
                and re.match(r"concentrations\b", above.row.label, re.I)
                and re.search(r"\w specialization\b", entry.row.label, re.I)
                and sum(
                    isinstance(e, Group) and "specialization" in e.row.label.casefold()
                    for e in above.entries
                )
                >= 2
            ):
                result[-1] = replace(above, entries=[*above.entries, entry])
            else:
                result.append(entry)
        return result

    def children(
        self, group: Group, component: Component, *, option: bool = False
    ) -> list[RequirementNode]:
        nodes: list[RequirementNode] = []
        group = replace(group, entries=self.regroup(group.entries))
        outer, self.language = self.language, None
        index = 0
        extra_paths = False
        while index < len(group.entries):
            entry = group.entries[index]
            if either := self.either(group, index):
                nodes.append(either[0])
                index = either[1]
                continue
            node, index = self.read(group, index, component, option=option)
            if isinstance(entry, Row):
                # "Students may choose to complete a concentration": nobody has to.
                extra_paths = extra_paths or _OPTIONAL_PATH.search(entry.label) is not None
            elif extra_paths and node is not None and _PATHS.search(node.label):
                node = node.model_copy(update={"optional": True})
            if isinstance(entry, Row) and node is not None and not entry.codes:
                node = node.model_copy(
                    update={"min_grade": node.min_grade or self.footnote_grade(entry)}
                )
            if node is not None:
                nodes.append(node)
            if isinstance(entry, Row):
                nodes.extend(
                    self.footnote(entry, node.id if node else "note", one_row=node is not None)
                )
        if self.language:
            nodes.append(self.language)
        self.language = outer
        return nodes

    def either(self, group: Group, index: int) -> tuple[RequirementNode, int] | None:
        """Course rows, a row that only says "or", and the course rows to take instead."""
        entries = group.entries
        head = entries[index]
        if not isinstance(head, Row):
            return None
        amount = None if head.codes else selection(head.label, head.hours)
        if not head.codes and amount != Quantity(1, 1, courses=True):
            return None
        sides: list[list[Row]] = [[]]
        end = index + (not head.codes)
        while end < len(entries):
            row = entries[end]
            if not isinstance(row, Row):
                break
            if row.label.casefold() == "or":
                sides.append([])
            elif row.codes and not row.alternative:
                sides[-1].append(row)
            else:
                break
            end += 1
        if len(sides) == 1 or not all(sides):
            return None
        hours = head.hours if not head.codes else None
        printed = [[row.hours for row in side] for side in sides]
        if hours is None and all(all(side) for side in printed):
            sums = {sum(h.min for h in side if h) for side in printed}
            if len(sums) != 1:
                return None
            hours = HourRange(min=min(sums), max=min(sums))
        paths = [
            AllNode(id=self.node_id(label), label=label, children=tuple(map(self.course_row, side)))
            for side in sides
            if (label := " and ".join(code for row in side for code in row.codes))
        ]
        return AnyNode(
            id=self.node_id("Course options"),
            label="Course options",
            hours=hours,
            children=tuple(path.children[0] if len(path.children) == 1 else path for path in paths),
        ), end

    def read(
        self, group: Group, index: int, component: Component, *, option: bool
    ) -> tuple[RequirementNode | None, int]:
        """The requirement that starts at ``index``, and where the next one starts."""
        entries = group.entries
        entry = entries[index]
        index += 1
        if isinstance(entry, Group):
            return self.group(entry, component), index
        if not entry.label:
            return None, index
        said = sentences(entry.label)
        if grades := [printed for s in said if (printed := grade_rule(s))]:
            self.notes.grade = self.notes.grade or grades[0]
            # What stands beside the grade describes the block, so only its conditions count.
            for sentence in said:
                if not grade_rule(sentence):
                    self.read_prose(sentence)
            return None, index
        following = entries[index] if index < len(entries) else None
        if entry.codes:
            return self.alternatives(group, entry, index)
        amount = selection(entry.label, entry.hours)
        if _INTRODUCTION.fullmatch(entry.label) or (
            amount is None and _EVERYTHING.search(entry.label)
        ):
            return None, index
        choice = amount is not None or _CHOOSE.search(entry.label) is not None
        if _PREAMBLE.match(entry.label):
            amount, choice = None, False
        elif choice and isinstance(following, Row) and following.depth <= entry.depth:
            # "Four courses from EMCH 300 and above" is complete without the rows after it.
            ranged = counted_range(entry.label, self.reference.subjects) is not None
            choice = not ranged or _LISTED.search(entry.label) is not None
        if amount is None and _OPTIONAL_PATH.search(entry.label):
            said = sentences(entry.label)
            offers = [s for s in said if _OPTIONAL_PATH.search(s)]
            for offer in offers:
                if "in place of" not in offer.casefold():
                    self.read_prose(offer)
            entry = replace(entry, label=" ".join(s for s in said if s not in offers))
            if not entry.label and not entry.hours:
                return None, index
        if (area := _ANY_IN_AREA.search(entry.label)) and following is not None:
            # The courses listed below it are only a recommendation.
            _, end = self.take_options(entries, index, entry)
            return self.note_row(replace(entry, label=f"{area[1]} course(s)"), group), end
        if amount is not None and isinstance(following, Group) and _LISTED.search(entry.label):
            return self.among(entry, amount, group, index, component), len(entries)
        if choice and following is not None:
            options, end = self.take_options(entries, index, entry)
            if options:
                chosen = self.choose(group, entry, amount, options)
                if _FOR_CORE.search(entry.label):
                    chosen = self.for_core(chosen, amount)
                return chosen, end
        if entry.hours and isinstance(following, Row) and following.depth > entry.depth:
            options, end = self.take_options(entries, index, entry)
            known = [self.reference.hours.get(code) for row in options for code in row.codes[:1]]
            listed = sum(hours.min for hours in known if hours)
            if _BANNED.search(entry.label):
                return self.choose(group, entry, None, options), end
            if entry.hours.min > 0 and listed > entry.hours.max:
                # "Science elective, 4 hours" over a longer list: a choice in all but name.
                for sentence in sentences(entry.label)[1:]:
                    self.read_prose(sentence)
                span = Quantity(int(entry.hours.min), int(entry.hours.max), courses=False)
                return self.choose(group, entry, span, options), end
        if component == "carolina_core":
            if path := self.language_paths(entry.label, None):
                self.language = path
                return None, index
            if self.language and outcomes_in(entry.label) == ("GFL",):
                path = self.language.model_copy(update={"hours": entry.hours})
                self.language = None
                return path, index
        if option and entry.label.endswith(":") and entry.hours is None:
            return None, index
        return self.note_row(entry, group, option=option), index

    def for_core(self, chosen: RequirementNode, amount: Quantity | None) -> RequirementNode:
        """A choice that has to fill some Core area, not the one it is printed under. A named
        course that carried no Core credit when it was taken does not meet it."""
        codes = tuple(dict.fromkeys(referenced_courses(chosen)))
        plain = isinstance(chosen, AnyNode) and all(
            isinstance(n, CourseNode)
            or (isinstance(n, AnyNode) and all(isinstance(c, CourseNode) for c in n.children))
            for n in chosen.children
        )
        if not plain or not amount or not amount.courses:
            apart = {"co_satisfy": True, "hours": None, "component": self.kind}
            return chosen.model_copy(update=apart)
        return CountNode(
            id=self.node_id("named-core-course"),
            label="Named course for the Carolina Core",
            n=amount.amount,
            component="major" if self.kind == "major" else "minor",
            applied_in="carolina_core",
            co_satisfy=True,
            min_grade=chosen.min_grade,
            filter=CourseFilter(courses=codes, outcomes=get_args(CoreOutcome), match="all"),
        )

    def alternatives(self, group: Group, entry: Row, index: int) -> tuple[RequirementNode, int]:
        """A course and the ``or`` rows after it."""
        child = self.course_row(entry)
        others: list[RequirementNode] = []
        while index < len(group.entries):
            following = group.entries[index]
            if not isinstance(following, Row) or not following.alternative:
                break
            index += 1
            if following.codes:
                others.append(self.course_row(following))
            elif node := self.note_row(following, group, option=True):
                others.append(node)
        if others:
            child = AnyNode(
                id=self.node_id("choose-course"),
                label="Choose a course",
                children=(child, *others),
            )
        return child, index

    def among(
        self,
        row: Row,
        amount: Quantity | None,
        group: Group,
        start: int,
        component: Component,
    ) -> RequirementNode:
        """A choice between whole blocks, such as one of several areas."""
        nodes = [
            node
            for entry in group.entries[start:]
            if isinstance(entry, Group)
            and (node := self.group(entry, component)) is not None
            and not node.optional
        ]
        hours = row.hours or group.row.hours or printed_hours(group.row.label)
        if start > 1 and any(isinstance(e, Group) or e.codes for e in group.entries[: start - 1]):
            hours = row.hours
        whole = re.search(r"\b(?:courses?|hours?|credits?)\b", row.label, re.I) is None
        if amount and amount.courses and whole and amount.amount <= len(nodes):
            return AnyNode(
                id=self.node_id("choose-area"),
                label="Choose an area",
                n=amount.amount,
                hours=hours,
                children=tuple(nodes),
            )
        return self.manual(
            "Course options", "Choice count or filters require advisor review.", hours=hours
        )

    def collapsed(self, group: Group, component: Component, *, optional: bool) -> ManualNode:
        """A block we name but do not read, such as graduation with distinction."""
        for row in group.rows():
            for sentence in sentences(row.label):
                if SHARING.search(sentence):
                    self.sharing |= shared_components(sentence, self.kind) or set()
        label = short_label(group.row.label)
        node = self.manual(
            label,
            "Optional. See the bulletin for what it asks."
            if optional
            else "Your advisor confirms the plan for this block.",
            hours=group.row.hours or printed_hours(group.row.label),
        )
        return node.model_copy(update={"optional": optional, "component": component})

    def history(self, group: Group, hours: HourRange | None) -> list[RequirementNode] | None:
        """One history course beyond the Core one, so that U.S. and other history are covered."""
        direct = [entry for entry in group.entries if isinstance(entry, Row)]
        if len(direct) < len(group.entries) or not hours:
            return None
        if not any(row.link == HISTORY_PATH for row in direct):
            return None
        accepted = tuple(sorted({c for codes in self.reference.history for c in codes}))
        if not accepted:
            return None
        self.cited.add(HISTORY_PATH)
        return [
            CreditsNode(
                id=self.node_id("history-course"),
                label="U.S. or non-U.S. history course",
                hours=hours,
                required_hours=hours.min,
                filter=CourseFilter(courses=accepted),
            ),
            AttestNode(
                id=self.node_id("history-mix"),
                label="One U.S. and one non-U.S. history course",
                prompt="Of your Carolina Core history course and this one, is one U.S. history "
                "and the other non-U.S. history?",
            ),
        ]

    def group(
        self, group: Group, default: Component, *, grade: MinGrade | None = None
    ) -> RequirementNode | None:
        row = group.row
        if BACKGROUND.match(row.label):
            return None
        named = re.sub(r"\bminor\b", " ", row.label, flags=re.I) if self.kind == "major" else ""
        component = default
        if self.kind == "major" and (row.level or 0) <= 0:
            component = component_of(named, default)
        hours = row.hours or printed_hours(row.label)
        prose_text = " ".join(entry.label for entry in group.rows())
        extra = _PATHS.search(row.label) is not None and _OPTIONAL_PATH.search(prose_text)
        if _EXTRA.search(row.label):
            return self.collapsed(group, component, optional=True)
        if self.kind == "major" and _SECOND_AREA.search(short_label(row.label, row.label)):
            optional = bool(
                re.search(r"optional", row.label, re.I)
                or re.search(r"(?:does|do) not require|\boptional\b", prose_text, re.I)
                or (hours is not None and hours.min == 0)
            )
            return self.collapsed(group, component, optional=optional)
        before, self.notes = self.notes, Notes()
        outer = self.part_grade
        parts = [(name, g) for name, g in self.part_grades if name in row.label.casefold()]
        part = [g for _, g in parts]
        self.part_grade = strictest(*part) or outer
        self.part_courses.update((p, c, g) for p, g in parts for r in group.rows() for c in r.codes)
        label = short_label(row.label)
        children: list[RequirementNode]
        if (found := self.history(group, hours)) is not None:
            children = found
        elif (
            _ELECTIVES.search(row.label)
            and _FREE.search(prose_text or row.label)
            and not any(isinstance(e, Group) or e.codes for e in group.entries)
        ):
            printed = next((r.hours for r in group.rows() if r.hours is not None), None)
            children = [self.free_electives(printed or hours)]
        elif options := self.is_choice(group):
            amount = selection(row.label, hours)
            children = [self.choose(Group(Row("")), row, amount, options)]
        else:
            children = self.children(group, component)
            if component == "carolina_core" and hours is not None and hours.max == 0:
                # Zero hours: met by a course that already counts somewhere else.
                children = [
                    n.model_copy(update={"co_satisfy": True, "hours": None}) for n in children
                ]
        identifier = self.node_id(label)
        if row.offers and len(children) > 1:
            article = "an" if row.offers[0] in "aeiou" else "a"
            name = f"Choose {article} {row.offers}"
            children = [AnyNode(id=self.node_id(name), label=name, children=tuple(children))]
        children = self.concentrations(group, self.once(children), hours)
        children = self.settle(group, children, hours, component)
        semesters = SEMESTERS.match(row.label)
        if semesters and hours is None and int(semesters[1]) > len(children):
            children.append(
                self.manual(
                    "More semesters",
                    f"The bulletin asks for {semesters[1]} semesters of these courses. An advisor "
                    "counts the repeated ones.",
                )
            )
        children.extend(self.footnote(row, identifier))
        inside = self.notes.grade
        children.extend(self.flush(before))
        if not children:
            asks = re.search(r"\b(?:hours|credits)\b", prose_text, re.I)
            if (hours is None and not asks) or (hours is not None and hours.max == 0):
                self.part_grade = outer
                return None
            children.append(self.manual("Catalog rule", "Empty published requirement block."))
        own = self.grade(row) or inside or grade or strictest(*part)
        lowest = strictest(own, self.part_grade) if own else None
        self.part_grade = outer
        areas = outcomes_in(row.label) if component == "carolina_core" else ()
        return AllNode(
            id=identifier,
            label=label,
            children=tuple(children),
            hours=hours,
            component=component,
            core_area=areas[0] if len(areas) == 1 else None,
            min_grade=lowest,
            optional="optional" in row.label.casefold() or bool(extra),
        )

    @staticmethod
    def is_choice(group: Group) -> list[Row]:
        """The options, when the heading of a block is itself a choice."""
        options = [entry for entry in group.entries if isinstance(entry, Row)]
        if len(options) < len(group.entries) or not any(row.codes for row in options):
            return []
        if _EVERYTHING.search(group.row.label) or not _CHOOSE.search(group.row.label):
            return []
        # A choice among the rows means the heading only introduces them.
        return [] if any(_CHOOSE.search(row.label) for row in options) else options

    def concentrations(
        self, group: Group, children: list[RequirementNode], hours: HourRange | None
    ) -> list[RequirementNode]:
        """Merge paths of which a student takes one, unless the hours show they need all."""
        options = [
            n
            for n in children
            if isinstance(n, AllNode)
            and _PATHS.search(n.label)
            and not re.fullmatch(r"\w+s", n.label)  # "Concentrations" holds the paths.
        ]
        places = [n for n in options if _PLACE.fullmatch(n.label)]
        if places and len(options) - len(places) > len(places):
            # "Specialization A" and "Specialization B" are places for the named ones after them.
            named = [n.model_copy(update={"optional": False}) for n in options if n not in places]
            choice = AnyNode(
                id=self.node_id("choose-concentration"),
                label="Choose concentrations",
                n=len(places),
                children=tuple(named),
            )
            return [*(n for n in children if n not in options), choice]
        spans = hours is not None and hours.min < hours.max
        about = any(isinstance(entry, Row) and not entry.codes for entry in group.entries)
        if options == children and spans and about and all(n.hours == hours for n in options):
            # Every path prints the whole range of the major, and prose describes the major
            # itself. So the paths are extra, and the student plans the major with an advisor.
            return [
                self.manual(
                    "Major courses", "The student plans these courses with an advisor.", hours=hours
                ),
                *(n.model_copy(update={"optional": True}) for n in children),
            ]
        blocks = [n for n in children if isinstance(n, AllNode) and n.hours and not n.optional]
        if (
            hours is not None
            and hours.min > 0
            and len(blocks) == len(children) >= 2
            and all(hours.min <= n.hours.min <= hours.max for n in blocks if n.hours)
        ):
            # Each block fills the hours alone, so they are versions of the same major.
            return [
                AnyNode(
                    id=self.node_id("choose-one"),
                    label="Choose one version",
                    children=tuple(children),
                )
            ]
        if versions := self.versions(children, options, hours):
            return versions
        electives = [n for n in children if "major elective" in n.label.casefold()]
        swap = len(electives) == 1 and any(
            "in place of" in entry.label.casefold()
            for block in group.entries
            if isinstance(block, Group) and "major elective" in block.row.label.casefold()
            for entry in block.entries
            if isinstance(entry, Row)
        )
        if options and swap:
            first = electives[0]
            paths = tuple(n.model_copy(update={"optional": False}) for n in options)
            choice = AnyNode(
                id=self.node_id("major-electives-or-concentration"),
                label="Major electives or concentration",
                children=(first, *paths),
            )
            return [choice if n is first else n for n in children if n not in options]
        needed = [n for n in options if not n.optional]
        rest = sum(self.demand(n)[0] for n in children if n not in needed)
        if not needed or (len(needed) < 2 and (hours is None or rest < hours.min)):
            return children
        if hours is not None and rest + sum(self.demand(n)[0] for n in needed) <= hours.max:
            return children
        if hours is not None and hours.min <= rest <= hours.max:
            # The other blocks already make up the hours, so the paths are extra.
            return [n.model_copy(update={"optional": True}) if n in needed else n for n in children]
        amount = self.paths_to_take(needed, rest, hours)
        if amount is None:
            return [
                self.manual(
                    "Concentrations",
                    "The printed hours do not show how many of these paths a student takes.",
                    hours=hours,
                ),
                *(n.model_copy(update={"optional": True}) if n in needed else n for n in children),
            ]
        choice = AnyNode(
            id=self.node_id("choose-concentration"),
            label="Choose a concentration" if amount == 1 else "Choose concentrations",
            n=amount,
            children=tuple(needed),
        )
        return [choice if n is needed[0] else n for n in children if n not in needed[1:]]

    def paths_to_take(
        self, paths: Sequence[RequirementNode], rest: float, hours: HourRange | None
    ) -> int | None:
        """How many paths fill the block, when its hours leave no doubt.

        Paths may differ in hours, so the number holds only if any that many of them fit.
        """
        if hours is None:
            return 1
        sizes = sorted(self.demand(path)[0] for path in paths)
        for amount in range(1, len(sizes)):
            if rest + sum(sizes[:amount]) >= hours.min and (
                rest + sum(sizes[-amount:]) <= hours.max
            ):
                return amount
        # The page adds up to a little too much, but one path fills it and two never fit.
        one = rest + sizes[0] >= hours.min and rest + sum(sizes[:2]) > hours.max
        return 1 if one else None

    def versions(
        self,
        children: list[RequirementNode],
        options: list[AllNode],
        hours: HourRange | None,
    ) -> list[RequirementNode]:
        """Concentrations that replace the general major, although the page says "optional".

        The hours show it: a concentration prints about as many as the whole major, and both
        together would exceed the most the major can take.
        """
        paths = [n for n in options if n.optional and n.hours]
        general = [n for n in children if n not in options]
        least = sum(self.demand(n)[0] for n in general)
        if hours is None or not paths or len(paths) != len(options) or not least:
            return []
        shared = {n.course for g in general for n in iter_nodes(g) if isinstance(n, CourseNode)}

        def replaces(path: AllNode, printed: HourRange) -> bool:
            twice = sum(
                self.demand(n)[0]
                for n in path.children
                if shared.intersection(referenced_courses(n))
            )
            return printed.min >= least and least + printed.min - twice > hours.max

        if not all(replaces(path, path.hours) for path in paths if path.hours):
            return []
        whole = AllNode(
            id=self.node_id("general-major"), label="General major", children=tuple(general)
        )
        return [
            AnyNode(
                id=self.node_id("choose-one"),
                label="Choose one version",
                children=(
                    whole,
                    *(
                        n.model_copy(
                            update={"optional": False, "label": n.label.removesuffix(" Optional")}
                        )
                        for n in paths
                    ),
                ),
            )
        ]

    @staticmethod
    def once(children: list[RequirementNode]) -> list[RequirementNode]:
        """Drop a required course printed twice in one block. Nobody can take it twice."""
        seen: set[str] = set()
        kept: list[RequirementNode] = []
        for node in children:
            if isinstance(node, CourseNode):
                if node.course in seen:
                    continue
                seen.add(node.course)
            kept.append(node)
        return kept

    # Hours

    def demand(self, node: RequirementNode) -> tuple[float, bool]:
        """The least hours a block can ask for, and whether that is all of it."""
        if node.optional or node.co_satisfy or isinstance(node, AttestNode):
            return 0, True
        if isinstance(node, CourseNode):
            hours = node.hours or self.reference.hours.get(node.course)
            return (hours.min, True) if hours else (0, False)
        if isinstance(node, CreditsNode):
            return node.required_hours, True
        if node.id in self.conditions:
            return 0, True
        if isinstance(node, AnyNode) and node.hours is not None:
            return node.hours.min, True
        if isinstance(node, CountNode | ManualNode):
            return (node.hours.min, True) if node.hours else (0, False)
        parts = [self.demand(child) for child in node.children]
        whole = all(known for _, known in parts)
        amounts = sorted(amount for amount, _ in parts)
        if isinstance(node, AnyNode):
            amounts = amounts[: node.n]
        elif node.hours is not None and not whole:
            return max(sum(amounts), node.hours.min), True
        return sum(amounts), whole

    def settle(
        self,
        group: Group,
        children: list[RequirementNode],
        hours: HourRange | None,
        component: Component,
    ) -> list[RequirementNode]:
        """Compare what we read with the published hours, so a misreading cannot pass."""
        if hours is None or (not children and hours.min == 0):
            return children
        if not children:
            if any(isinstance(entry, Group) for entry in group.entries):
                return children
            return [
                self.manual(
                    "Catalog rule", "The bulletin describes this block in prose.", hours=hours
                )
            ]
        parts = [self.demand(child) for child in children]
        total = sum(amount for amount, _ in parts)
        # "Select 6-9 hours" can fill a gap by itself. The block's own hours still count.
        room = sum(
            child.hours.max - child.hours.min
            for child in children
            if isinstance(child, CreditsNode) and child.hours and not child.optional
        )
        printed = max((r.hours.max for r in group.totals if r.hours), default=hours.max)
        if total > max(hours.max, printed):
            listed = [n for n in children if not n.co_satisfy and not n.optional]
            pool = _pooled(listed, together=True)
            named = re.search(r"\belectives?\b", group.row.label, re.I) is not None
            long = len(listed) >= 4 and total >= 2 * hours.max
            if pool and (named or long) and hours.min > 0:
                # A list much longer than its hours is a list to choose from.
                return [
                    *(n for n in children if n not in listed),
                    CreditsNode(
                        id=self.node_id("elective-options"),
                        label="Elective options",
                        hours=hours,
                        required_hours=hours.min,
                        filter=pool,
                    ),
                ]
            if total <= hours.max + 4:
                # The page contradicts itself by a course or so. Show what it lists.
                note = self.manual(
                    "Hours do not add up",
                    "The courses listed here exceed the published hours of this block.",
                )
                self.conditions.add(note.id)
                return [*children, note]
            return [
                self.manual(
                    "Course list",
                    "The listed courses exceed the published hours, so an advisor must confirm "
                    "which are needed.",
                    hours=hours,
                )
            ]
        nested = any(isinstance(entry, Group) for entry in group.entries)
        # Program blocks fall short on paper, since electives or a minor fill the rest.
        filled = component not in ("major", "minor")
        if (
            total + room < hours.min
            and all(known for _, known in parts)
            and not (nested and filled)
        ):
            return [
                *children,
                self.manual(
                    "Hours not listed",
                    "The bulletin asks for more hours here than the courses it lists.",
                    hours=HourRange(min=hours.min - total, max=hours.max - total),
                ),
            ]
        return children
