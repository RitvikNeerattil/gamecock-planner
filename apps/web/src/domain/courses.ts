import type { CourseRecord } from "../api/types";

/** What the catalog can hold. Transfer codes such as `MATH 1XX` are not in it. */
const CATALOG_CODE = /^[A-Z]{4} [A-Z]?\d{3}[A-Z]{0,2}$/;
const CODE = /^([A-Z]{2,6}) ?((?:[A-Z]?\d{3}[A-Z]{0,2}|\d(?:XX|--)[A-Z]?|TRN|XXX))$/;
const PLACEHOLDER = /(?:(?:XX|--)[A-Z]?|TRN)$/;
const TERM = /^(Spring|Summer|Fall) ((?:19|20)\d{2})$/;

export const SEASONS = ["Spring", "Summer", "Fall"] as const;

/** `csce145` gives `CSCE 145`. Null when it does not look like a course code. */
export function normalizeCode(raw: string): string | null {
  const match = CODE.exec(raw.trim().toUpperCase().replace(/\s+/g, " "));
  return match ? `${match[1]} ${match[2]}` : null;
}

export function isCatalogCode(code: string): boolean {
  return CATALOG_CODE.test(code);
}

/** Transfer credit without a match here, such as `MATH 1XX`. Two of them can be two courses. */
export function isPlaceholder(code: string): boolean {
  return PLACEHOLDER.test(code);
}

export function isTerm(value: string): boolean {
  return TERM.test(value);
}

/** Sortable value. Null when the record has no term. */
export function termOrder(term: string | null | undefined): number | null {
  const match = term ? TERM.exec(term) : null;
  return match
    ? Number(match[2]) * 3 + SEASONS.indexOf(match[1] as (typeof SEASONS)[number])
    : null;
}

export function describeRecord(record: Pick<CourseRecord, "code" | "term">): string {
  return record.term ? `${record.code}, ${record.term}` : record.code;
}

/** `4` stays `4`, `1.500` becomes `1.5`. */
export function formatHours(hours: number): string {
  return String(Math.round(hours * 1000) / 1000);
}

export function hoursText(hours: number): string {
  return `${formatHours(hours)} ${hours === 1 ? "hour" : "hours"}`;
}
