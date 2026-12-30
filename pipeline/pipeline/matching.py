"""Match major maps to bulletin programs and to the concentrations inside them."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from pipeline.discover import MapLink, title_id

# Maps whose printed title differs from the bulletin's own name for the same program.
ALIASES: Mapping[str, str] = {
    "chemistry-bsc": "chemistry-bschem",
    "cyber-intelligence-bs": "cyber-intelligence",
    "criminology-and-criminal-justice-ba": "criminology-criminal-justice-ba",
    "film-and-media-ba": "media-arts-ba",
    "nursing-rnto-bsn-bsn": "nursing-rn-bsn",
    "psychology-ba": "experimental-psychology-ba",
    "psychology-bs": "experimental-psychology-bs",
}
_GENERAL = re.compile(
    r"(?:major with )?no concentration|general(?: geology| geography)?(?: concentration)?", re.I
)
# Plans for finishing in three years. They repeat the major map in another order.
_ACCELERATED = re.compile(r"[_-](?:asp|3yr-?plan|accelerated)(?=[_.-])", re.I)
_FILLER = frozenset(
    [
        "and",
        "in",
        "major",
        "concentration",
        "specialization",
        "option",
        "ba",
        "bs",
        "bm",
        "bfa",
        "bsba",
    ]
)


@dataclass(frozen=True)
class ProgramMap:
    """A map of one program. An empty concentration means the major in general."""

    link: MapLink
    concentration: str = ""


def split_title(title: str) -> tuple[str, str]:
    """``Statistics: [major with no concentration]`` is the general Statistics map."""
    base, _, concentration = title.partition(":")
    if note := re.search(r"\s*\[([^\]]+)\]\s*$", base):
        base, concentration = base[: note.start()], note[1]
    concentration = concentration.strip().strip("[]")
    return base.strip(), "" if _GENERAL.fullmatch(concentration) else concentration


def _program_id(title: str, degree: str) -> str:
    identifier = title_id(f"{title.replace('&', ' and ')}, {degree}")
    return ALIASES.get(identifier, identifier)


def _plain(identifier: str) -> str:
    return "-".join(part for part in identifier.split("-") if part != "and")


def match_maps(entries: Iterable[MapLink], identifier: str) -> tuple[ProgramMap, ...]:
    """Every map of a program, the general one first."""
    found: list[ProgramMap] = []
    for entry in entries:
        if _ACCELERATED.search(entry.url):
            continue
        base, concentration = split_title(entry.title)
        degree = re.sub(r"(?<=\.[A-Z])$", ".", entry.degree or "")
        if note := re.fullmatch(r"((?:[A-Z]\.?)+)\s+(?:\((\w+)\)|(\w+))", degree):
            degree, special = note[1], note[2] or note[3]
            concentration = concentration or special
        if entry.program_id == identifier or (
            degree and _plain(_program_id(base, degree)) == _plain(identifier)
        ):
            found.append(ProgramMap(entry, concentration))
    found.sort(key=lambda item: (item.concentration.casefold(), item.link.url))
    if len(found) == 1:
        found = [ProgramMap(found[0].link)]
    names = [item.concentration for item in found]
    if len(set(names)) != len(names):
        raise ValueError(
            f"Several maps match {identifier}: {', '.join(item.link.url for item in found)}"
        )
    return tuple(found)


def title_words(title: str, program_title: str) -> frozenset[str]:
    def split(value: str) -> set[str]:
        return set(re.findall(r"[a-z0-9]+", value.casefold().replace(".", "")))

    if _GENERAL.search(title) and not re.search(r"\bmajor in\b", title, re.I):
        return frozenset()
    return frozenset(split(title) - split(program_title) - _FILLER)


def pair_titles(
    program_title: str, first: tuple[str, ...], second: tuple[str, ...]
) -> tuple[tuple[int, int], ...]:
    """Pair the maps of two sources that describe the same concentration."""
    if len(first) == len(second) == 1:
        return ((0, 0),)
    left = [title_words(title, program_title) for title in first]
    right = [title_words(title, program_title) for title in second]
    scores = sorted(
        (
            (1.0 if a == b else len(a & b) / len(a | b), i, j)
            for i, a in enumerate(left)
            for j, b in enumerate(right)
        ),
        key=lambda item: (-item[0], item[1], item[2]),
    )
    pairs: list[tuple[int, int]] = []
    for score, i, j in scores:
        if score >= 0.4 and i not in {a for a, _ in pairs} and j not in {b for _, b in pairs}:
            pairs.append((i, j))
    # One map left over in each source is the same concentration under two names.
    rest = [i for i in range(len(first)) if i not in {a for a, _ in pairs}]
    others = [j for j in range(len(second)) if j not in {b for _, b in pairs}]
    if len(rest) == len(others) == 1:
        pairs.append((rest[0], others[0]))
    return tuple(sorted(pairs))
