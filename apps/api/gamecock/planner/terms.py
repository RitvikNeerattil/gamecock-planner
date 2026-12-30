"""The terms a plan may use."""

from gamecock.courses import term_key
from gamecock.domain.catalog import Season
from gamecock.domain.student import PlanPreferences, TermLabel

_LAST_YEAR = 2099  # The last one a term label can hold.
_NEXT = {"Spring": "Summer", "Summer": "Fall", "Fall": "Spring"}


def season_of(term: TermLabel) -> Season:
    match term.split()[0]:
        case "Fall":
            return "fall"
        case "Spring":
            return "spring"
        case _:
            return "summer"


def following(term: TermLabel) -> TermLabel:
    season, year = term.split()
    return f"{_NEXT[season]} {int(year) + (season == 'Fall')}"


def term_range(prefs: PlanPreferences) -> tuple[TermLabel, ...]:
    """``max_terms`` terms from the first one. A summer the student starts in is kept."""
    terms: list[TermLabel] = []
    term = prefs.start_term
    while len(terms) < prefs.max_terms and int(term.split()[1]) <= _LAST_YEAR:
        if term == prefs.start_term or prefs.include_summers or season_of(term) != "summer":
            terms.append(term)
        term = following(term)
    return tuple(terms)


def limit_for(term: TermLabel, prefs: PlanPreferences) -> int:
    if season_of(term) == "summer":
        return min(prefs.max_hours, prefs.max_summer_hours)
    return prefs.max_hours


def in_order(terms: set[TermLabel]) -> tuple[TermLabel, ...]:
    return tuple(sorted(terms, key=term_key))
