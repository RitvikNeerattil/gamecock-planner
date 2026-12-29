/**
 * The same grade rules as apps/api/gamecock/domain/grades.py and transcript/rows.py, so that an
 * edit updates the totals at once. totals.test.ts runs both against the shared fixtures.
 */
import type { Origin, RecordStatus } from "../api/types";

export const GRADE_POINTS: Readonly<Record<string, number>> = {
  A: 4, "B+": 3.5, B: 3, "C+": 2.5, C: 2, "D+": 1.5, D: 1, F: 0, WF: 0, FN: 0,
};
const PASSING_NO_POINTS = new Set(["S", "SC", "S+"]);
const NO_CREDIT = new Set(["F", "FN", "WF", "W", "U", "UN", "I", "AUD", "NR"]);
const AWARDED_WITHOUT_LEVEL = new Set(["T", "TR", "CR"]);

export function normalizeGrade(raw: string): string {
  return raw.trim().toUpperCase().replaceAll(" ", "");
}

export function hasPoints(grade: string): boolean {
  return Object.hasOwn(GRADE_POINTS, grade);
}

export function countsInGpa(grade: string, origin: Origin): boolean {
  return origin === "usc" && hasPoints(grade);
}

/** Graded work at the University that counts as attempted, whether or not it was passed. */
export function isGradedAttempt(grade: string): boolean {
  return hasPoints(grade) || PASSING_NO_POINTS.has(grade) || grade === "U";
}

export function classify(raw: string, origin: Origin): RecordStatus {
  const grade = normalizeGrade(raw);
  const key = origin === "usc" ? grade : grade.replace(/^T/, "");
  if (key === "W") return "withdrawn";
  if (NO_CREDIT.has(key)) return "no_credit";
  if (hasPoints(key)) {
    // Transfer work below a C is not applicable to any degree.
    return GRADE_POINTS[key]! >= (origin === "usc" ? 1 : 2) ? "completed" : "no_credit";
  }
  if (PASSING_NO_POINTS.has(grade)) return "completed";
  if (origin !== "usc" && AWARDED_WITHOUT_LEVEL.has(grade)) return "completed";
  return "unresolved";
}

interface GradeChoice {
  value: string;
  label: string;
}

const plain = (...values: string[]): GradeChoice[] =>
  values.map((value) => ({ value, label: value }));

const USC_GRADES: GradeChoice[] = [
  ...plain("A", "B+", "B", "C+", "C", "D+", "D", "F"),
  { value: "S", label: "S (satisfactory)" },
  { value: "SC", label: "SC (Spring 2020, C or better)" },
  { value: "S+", label: "S+ (Spring 2020, C or better)" },
  { value: "U", label: "U (unsatisfactory)" },
  { value: "UN", label: "UN (unsatisfactory, stopped attending)" },
  { value: "W", label: "W (withdrawn)" },
  { value: "WF", label: "WF (withdrawn, failing)" },
  { value: "FN", label: "FN (failed, stopped attending)" },
  { value: "I", label: "I (incomplete)" },
  { value: "NR", label: "NR (no record)" },
  { value: "AUD", label: "AUD (audited)" },
];

const TRANSFER_GRADES: GradeChoice[] = [
  { value: "T", label: "T (credit accepted)" },
  { value: "TR", label: "TR (credit accepted)" },
  { value: "CR", label: "CR (credit accepted)" },
  ...plain("TA", "TB+", "TB", "TC+", "TC"),
  { value: "TD+", label: "TD+ (no credit)" },
  { value: "TD", label: "TD (no credit)" },
  { value: "TF", label: "TF (no credit)" },
  { value: "W", label: "W (withdrawn)" },
];

export function gradeChoices(origin: Origin): GradeChoice[] {
  return origin === "usc" ? USC_GRADES : TRANSFER_GRADES;
}
