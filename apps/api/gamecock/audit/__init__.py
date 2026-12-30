"""Public audit service. Catalog snapshots belong to the requested year."""

from gamecock.audit.check import check
from gamecock.audit.evaluate import evaluate
from gamecock.audit.normalize import Catalog, normalize
from gamecock.audit.problem import Problem
from gamecock.audit.solve import solve
from gamecock.domain.results import AuditResult
from gamecock.domain.student import AuditRequest


def audit(request: AuditRequest, catalog: Catalog) -> AuditResult:
    problem = Problem(normalize(request, catalog))
    assignment = solve(problem)
    result = evaluate(problem, assignment)
    check(problem, assignment, result)
    return result
