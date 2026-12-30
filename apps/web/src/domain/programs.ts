import type { ProgramSummary } from "../api/types";

/** Programs that may not be combined with this one. Either side may state the rule. */
export function conflicts(
  program: ProgramSummary, others: readonly ProgramSummary[],
): ProgramSummary[] {
  return others.filter((other) =>
    other.id !== program.id &&
    (other.excluded_with.includes(program.id) || program.excluded_with.includes(other.id)));
}

export function searchPrograms(
  programs: readonly ProgramSummary[], query: string, kind: ProgramSummary["kind"] | "all",
): ProgramSummary[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  return programs.filter((program) => {
    const text = `${program.title} ${program.college}`.toLowerCase();
    return (kind === "all" || program.kind === kind) && words.every((word) => text.includes(word));
  });
}
