import type { CourseRecord, ParseIssue } from "../api/types";
import { isPlaceholder, termOrder } from "./courses";

/** Row checks we repeat ourselves after each edit, so a fixed row loses its flag at once. */
const DERIVED = new Set(["unknown-grade", "missing-term", "possible-repeat", "totals-mismatch"]);

export interface RowIssue {
  code: string;
  message: string;
  warning: boolean;
  /** Possible repeats only: the attempt that would earn the credit instead. */
  later?: CourseRecord;
}

export function reviewKey(recordId: string, code: string): string {
  return `${recordId}/${code}`;
}

function laterAttempt(records: readonly CourseRecord[], index: number): CourseRecord | undefined {
  const row = records[index]!;
  if (row.superseded || row.status === "in_progress" || isPlaceholder(row.code)) return undefined;
  const at = termOrder(row.term);
  return records.find((other, position) => {
    if (position === index || other.code !== row.code || other.superseded) return false;
    if (other.status !== "completed") return false;
    const otherAt = termOrder(other.term);
    return at !== null && otherAt !== null && at !== otherAt ? otherAt > at : position > index;
  });
}

/** What still needs the student's attention, by record id. */
export function rowIssues(
  records: readonly CourseRecord[],
  parsed: readonly ParseIssue[],
  reviewed: readonly string[],
): Map<string, RowIssue[]> {
  const done = new Set(reviewed);
  const result = new Map<string, RowIssue[]>();
  records.forEach((row, index) => {
    const issues: RowIssue[] = [];
    if (row.status === "unresolved") {
      issues.push({
        code: "unknown-grade",
        warning: true,
        message: `We do not know the grade ${row.grade ?? ""}. This course counts for 0 hours until you confirm it.`,
      });
    }
    const later = laterAttempt(records, index);
    if (later) {
      issues.push({
        code: "possible-repeat",
        warning: false,
        message: `You also have ${later.code}${later.term ? ` in ${later.term}` : ""}. Most courses earn credit once.`,
        later,
      });
    }
    if (!row.term && row.status !== "in_progress") {
      issues.push({
        code: "missing-term",
        warning: false,
        message: "This course has no term. Some requirements depend on when you took it.",
      });
    }
    for (const issue of parsed) {
      if (issue.record_id === row.id && !DERIVED.has(issue.code)) {
        issues.push({
          code: issue.code, message: issue.message, warning: issue.severity !== "info",
        });
      }
    }
    const open = issues.filter((issue) => !done.has(reviewKey(row.id, issue.code)));
    if (open.length) result.set(row.id, open);
  });
  return result;
}

/** Problems with no row to stand next to, such as a line we could not read at all. */
export function generalIssues(parsed: readonly ParseIssue[]): ParseIssue[] {
  return parsed.filter((issue) => !issue.record_id && !DERIVED.has(issue.code));
}
