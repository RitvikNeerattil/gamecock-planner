import type { CourseRecord, TranscriptTotals } from "../api/types";
import { countsInGpa, GRADE_POINTS, isGradedAttempt } from "./grades";

export type Totals = Required<TranscriptTotals>;
export type TotalKey = keyof TranscriptTotals;

export function computeTotals(records: readonly CourseRecord[]): Totals {
  let attempted = 0;
  let earned = 0;
  let gpaHours = 0;
  let points = 0;
  for (const row of records) {
    if (row.status === "in_progress") continue;
    const grade = row.grade ?? "";
    if (row.origin === "usc" ? isGradedAttempt(grade) : row.status === "completed") {
      attempted += row.hours;
    }
    if (row.status === "completed" && !row.superseded) earned += row.hours;
    if (!row.excluded_from_gpa && countsInGpa(grade, row.origin)) {
      gpaHours += row.hours;
      points += row.hours * GRADE_POINTS[grade]!;
    }
  }
  return {
    attempted,
    earned,
    gpa_hours: gpaHours,
    quality_points: points,
    gpa: gpaHours ? points / gpaHours : null,
  };
}

/** Schools round or cut a GPA to two to four places. Accept those values and no others. */
function gpaMatches(computed: Totals, printed: number): boolean {
  const gpa = computed.gpa ?? 0;
  return [100, 1000, 10_000].some((scale) =>
    [0, 0.5].some((half) =>
      Math.abs(printed - Math.floor(gpa * scale + half + 1e-6) / scale) < 1e-6,
    ),
  );
}

/** Whether one printed total agrees with ours. Null when the transcript did not print it. */
export function totalMatches(
  key: TotalKey,
  computed: Totals,
  printed: TranscriptTotals,
): boolean | null {
  const value = printed[key];
  if (value == null) return null;
  return key === "gpa"
    ? gpaMatches(computed, value)
    : Math.abs((computed[key] ?? 0) - value) < 0.005;
}

/** Null when the transcript printed no totals, as with a list typed in by hand. */
export function totalsMatch(computed: Totals, printed: TranscriptTotals): boolean | null {
  const results = (Object.keys(computed) as TotalKey[])
    .map((key) => totalMatches(key, computed, printed))
    .filter((result) => result !== null);
  return results.length ? results.every(Boolean) : null;
}
