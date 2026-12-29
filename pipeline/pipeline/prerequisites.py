"""Tokenize and parse the logical structure of CourseLeaf prerequisite prose.

Parentheses and semicolons delimit scopes. A flat list may use a single explicit
operator and Oxford commas. Unparenthesized mixed operators are ambiguous in
catalog prose and stay unresolved, except where a semicolon delimits the groups.
"""

from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass

from gamecock.domain.grades import MinGrade
from gamecock.domain.prerequisites import (
    PrereqAll,
    PrereqAny,
    PrereqCourse,
    PrereqExpr,
    PrereqOther,
    PrereqRange,
)
from gamecock.domain.requirements import SubjectRange

from pipeline.facts import COURSE_PATTERN, GRADE, code, normalize

_GRADE = (
    r"(?:a\s+)?(?:grade\s+(?:of\s+)?)?(?P<letter>[ABCD]\+?)"
    r"\s+(?:or\s+(?:better|higher)\s+(?:or\s+concurrent\s+enrollment\s+)?(?:in|of)|in)\b"
)
_MINIMUM = r"(?:minimum\s+(?:grade\s+of\s+)?)"
_CONCURRENT = (
    r"(?:\(\s*(?:may be taken concurrently|concurrent(?:\s+enrollment)?(?:\s+allowed)?)\s*\)"
    r"|(?:or\s+)?concurrent\s+enrollment\s+in\b|may\s+be\s+taken\s+concurrently\b)"
)
_TOKEN = re.compile(
    rf"(?P<grade>(?:{_MINIMUM})?{_GRADE})|(?P<concurrent>{_CONCURRENT})"
    rf"|(?P<one>\b(?:(?:at\s+least\s+)?one\s+of(?:\s+the\s+following)?|either)\b\s*:?)"
    rf"|(?P<both>\b(?:both|each\s+of)\b\s*:?)"
    rf"|(?P<range>\b(?-i:{COURSE_PATTERN})\s+or\s+higher(?:\s+math)?\b)"
    rf"|(?P<course>\b(?-i:{COURSE_PATTERN})\b)|(?P<number>\b[A-Z]?\d{{3}}[A-Z]{{0,2}}\b)"
    r"|(?P<or>\bor\b|/)|(?P<and>\band\b|&)|(?P<comma>,)|(?P<semi>;)"
    r"|(?P<open>\()|(?P<close>\))|(?P<word>[^\s(),;/&]+|\S)",
    re.I,
)
_SEPARATOR = frozenset({"and", "or", "comma", "semi"})


@dataclass(frozen=True)
class Token:
    kind: str
    start: int
    end: int
    value: str


def tokenize(raw: str) -> tuple[Token, ...]:
    tokens: list[Token] = []
    for match in _TOKEN.finditer(raw):
        kind = match.lastgroup
        if kind is None:
            raise AssertionError("prerequisite token has no type")
        tokens.append(Token(kind, match.start(), match.end(), match[0]))
    return tuple(tokens)


def all_of(items: tuple[PrereqExpr, ...]) -> PrereqExpr:
    return items[0] if len(items) == 1 else PrereqAll(items=items)


def any_of(items: tuple[PrereqExpr, ...]) -> PrereqExpr:
    return items[0] if len(items) == 1 else PrereqAny(items=items)


def unresolved(raw: str) -> PrereqExpr:
    """Keep every word of unresolved clauses in short, reviewable fragments."""
    fragments = textwrap.wrap(raw, width=140, break_on_hyphens=False)
    return all_of(tuple(PrereqOther(text=fragment) for fragment in fragments))


@dataclass
class Parser:
    raw: str
    concurrent: bool

    def fallback(self, tokens: tuple[Token, ...]) -> PrereqExpr:
        return unresolved(self.raw[tokens[0].start : tokens[-1].end])

    def expression(
        self,
        tokens: tuple[Token, ...],
        grade: MinGrade | None = None,
        subject: str | None = None,
        *,
        concurrent: bool = False,
    ) -> PrereqExpr:
        original = tokens
        if not tokens:
            raise ValueError("empty term in prerequisite")
        one = False
        both = False
        # Handle "one of the following: A; B; C" where semicolons separate alternatives.
        if tokens[0].kind == "one" and (
            tokens[0].value.rstrip().endswith(":") or "following" in tokens[0].value.lower()
        ):
            clauses, _ = self.split(tokens[1:], frozenset({"semi"}))
            if len(clauses) > 1:
                return any_of(
                    tuple(
                        self.expression(part, grade, subject, concurrent=concurrent)
                        for part in clauses
                    )
                )
        # Split semicolon-delimited clauses before applying leading modifiers.
        clauses, _ = self.split(tokens, frozenset({"semi"}))
        if len(clauses) > 1:
            return all_of(
                tuple(
                    self.expression(part, grade, subject, concurrent=concurrent) for part in clauses
                )
            )
        # Prefix grade, "one of", and "both" apply to the following list. A locally
        # printed grade replaces the inherited grade for that atom or group.
        while tokens and tokens[0].kind in {"one", "grade", "concurrent", "both"}:
            head, *rest = tokens
            if head.kind == "grade":
                grade = GRADE.validate_python(self.grade(head))
                concurrent = concurrent or "concurrent" in head.value.lower()
            elif head.kind == "one":
                one = True
            elif head.kind == "both":
                both = True
            else:
                concurrent = True
            tokens = tuple(rest)
        if not tokens or (one and both):
            return self.fallback(original)
        parts, separators = self.split(tokens)
        operators = set(separators) - {"comma"}
        if both and "and" not in operators:
            return self.fallback(original)
        if "and" in operators and "or" in operators:
            for index, separator in enumerate(separators):
                start = parts[index + 1][0].start
                end = parts[index][-1].end
                boundary = self.raw[end:start].strip().lower()
                prefixed_tokens = [
                    token for token in parts[index + 1] if token.kind not in {"grade", "concurrent"}
                ]
                prefixed = prefixed_tokens[0].kind if prefixed_tokens else None
                after_one = prefixed_tokens[1].kind if len(prefixed_tokens) > 1 else None
                if (
                    separator == "or"
                    and boundary.startswith(",")
                    and index > 0
                    and separators[index - 1] == "and"
                    and "comma" not in separators[index + 1 :]
                    and "and" not in separators[index + 1 :]
                ):
                    operation = any_of
                elif (
                    separator == "and"
                    and prefixed == "one"
                    and after_one in {"course", "range", "open", "number"}
                    and "and" not in separators[index + 1 :]
                ):
                    operation = all_of
                else:
                    continue
                left = tuple(token for token in tokens if token.end <= end)
                right = tuple(token for token in tokens if token.start >= start)
                return operation(
                    (
                        self.expression(left, grade, subject, concurrent=concurrent),
                        self.expression(right, grade, subject, concurrent=concurrent),
                    )
                )
        if len(operators) > 1 or (one and "and" in operators):
            return self.fallback(original)
        if len(parts) > 1:
            children: list[PrereqExpr] = []
            for part in parts:
                child = self.expression(part, grade, subject, concurrent=concurrent)
                subject = child.course[:4] if isinstance(child, PrereqCourse) else None
                children.append(child)
            return any_of(tuple(children)) if one or "or" in operators else all_of(tuple(children))
        if tokens[0].kind == "open" and tokens[-1].kind == "close" and len(tokens) > 2:
            return self.expression(tokens[1:-1], grade, subject, concurrent=concurrent)
        if tokens[-1].kind == "concurrent" and len(tokens) > 1:
            concurrent = True
            tokens = tokens[:-1]
            return self.expression(tokens, grade, subject, concurrent=True)
        if len(tokens) == 1:
            token = tokens[0]
            if token.kind == "range":
                range_course = code(re.split(r"\s+or\s+", token.value, flags=re.I)[0])
                level = re.search(r"\d{3}", range_course)
                if level is not None:
                    return PrereqRange(
                        range=SubjectRange(subject=range_course[:4], min_number=int(level[0])),
                        min_grade=grade,
                        concurrent=concurrent or self.concurrent,
                    )
            if token.kind == "course" or (token.kind == "number" and subject is not None):
                course = code(token.value if token.kind == "course" else f"{subject} {token.value}")
                return PrereqCourse(
                    course=course, min_grade=grade, concurrent=concurrent or self.concurrent
                )
        return self.fallback(original)

    @staticmethod
    def grade(token: Token) -> str:
        match = re.fullmatch(rf"(?:{_MINIMUM})?{_GRADE}", token.value, re.I)
        if match is None:
            raise AssertionError("invalid grade token")
        return match["letter"].upper()

    @staticmethod
    def split(
        tokens: tuple[Token, ...],
        delimiters: frozenset[str] = _SEPARATOR,
    ) -> tuple[list[tuple[Token, ...]], list[str]]:
        depth = 0
        start = 0
        parts: list[tuple[Token, ...]] = []
        separators: list[str] = []
        for index, token in enumerate(tokens):
            if token.kind == "open":
                depth += 1
            elif token.kind == "close":
                depth -= 1
            elif not depth and token.kind in delimiters:
                if (
                    token.kind == "comma"
                    and index + 1 < len(tokens)
                    and tokens[index + 1].kind in {"and", "or"}
                ):
                    continue
                end = (
                    index - 1
                    if token.kind in {"and", "or"} and index and tokens[index - 1].kind == "comma"
                    else index
                )
                if end <= start:
                    raise ValueError("adjacent separators in prerequisite")
                parts.append(tokens[start:end])
                separators.append(token.kind)
                start = index + 1
            if depth < 0:
                raise ValueError("unmatched parenthesis in prerequisite")
        if depth or start == len(tokens):
            raise ValueError("incomplete prerequisite expression")
        parts.append(tokens[start:])
        return parts, separators


def parse_prerequisite(raw: str, *, concurrent: bool = False) -> PrereqExpr | None:
    clean = normalize(raw).strip(" .")
    if not clean:
        return None
    try:
        return Parser(clean, concurrent).expression(tokenize(clean))
    except ValueError, RecursionError:
        return unresolved(clean)
