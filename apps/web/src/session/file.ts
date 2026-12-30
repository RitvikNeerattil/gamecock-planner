/** The JSON file a student can save and open again. It has no field for a name or an ID. */
import type { CourseRecord, Origin, PlanPreferences, RecordStatus } from "../api/types";
import { isCatalogCode, isTerm } from "../domain/courses";
import {
  HOURS_RANGE, MAX_ITEMS, SUMMER_HOURS_RANGE, TERMS_RANGE, type PlanItem,
} from "../domain/plan";
import { MAX_PROGRAMS, MAX_RECORDS, type SavedSession, type Session } from "./state";

const FORMAT = "gamecock-planner";
const VERSION = 1;
export const MAX_FILE_BYTES = 1024 * 1024;

const ORIGINS: readonly Origin[] = ["usc", "transfer", "exam"];
const STATUSES: readonly RecordStatus[] = [
  "completed", "in_progress", "withdrawn", "no_credit", "unresolved",
];

export class SavedFileError extends Error {}

export function toFile(session: Session): string {
  return JSON.stringify(
    {
      format: FORMAT,
      version: VERSION,
      year: session.year,
      program_ids: session.programIds,
      records: session.records,
      attested: session.attested,
      choices: session.choices,
      reviewed: session.reviewed,
      preferences: session.preferences,
      plan: session.plan,
    },
    null,
    2,
  );
}

function fail(): never {
  throw new SavedFileError(
    "This file is damaged or was changed by hand. Open another copy or upload your transcript.",
  );
}

function text(value: unknown, max: number, min = 0): string {
  return typeof value === "string" && value.length >= min && value.length <= max ? value : fail();
}

function list<T>(value: unknown, max: number, read: (item: unknown) => T): T[] {
  return Array.isArray(value) && value.length <= max ? value.map(read) : fail();
}

function oneOf<T extends string>(value: unknown, options: readonly T[]): T {
  return options.find((option) => option === value) ?? fail();
}

function fields(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null ? value as Record<string, unknown> : fail();
}

function term(value: unknown): string {
  return typeof value === "string" && isTerm(value) ? value : fail();
}

function whole(value: unknown, { min, max }: { min: number; max: number }): number {
  return Number.isInteger(value) && (value as number) >= min && (value as number) <= max
    ? value as number : fail();
}

function preferences(value: unknown): PlanPreferences {
  const saved = fields(value);
  return {
    start_term: term(saved.start_term),
    max_hours: whole(saved.max_hours, HOURS_RANGE),
    include_summers: saved.include_summers === true,
    max_summer_hours: whole(saved.max_summer_hours, SUMMER_HOURS_RANGE),
    max_terms: whole(saved.max_terms, TERMS_RANGE),
    locked_terms: [...new Set(list(saved.locked_terms ?? [], TERMS_RANGE.max, term))],
  };
}

function planItem(value: unknown): PlanItem {
  const saved = fields(value);
  const { hours } = saved;
  if (hours != null && (typeof hours !== "number" || !(hours >= 0 && hours <= 200))) return fail();
  const course = saved.course == null ? null : text(saved.course, 20);
  const requirement = saved.requirement == null ? null : text(saved.requirement, 200, 1);
  if ((course === null) === (requirement === null)) return fail();
  if (course !== null && !isCatalogCode(course)) return fail();
  return {
    id: text(saved.id, 40, 1),
    course,
    requirement,
    label: text(saved.label, 300, 1),
    hours: hours ?? null,
    term: term(saved.term),
    locked: saved.locked === true,
  };
}

function record(value: unknown): CourseRecord {
  const row = fields(value);
  const { hours } = row;
  if (typeof hours !== "number" || !(hours >= 0 && hours <= 200)) return fail();
  // Copy known fields only, so nothing else in the file reaches the page or the server.
  return {
    id: text(row.id, 40, 1),
    code: text(row.code, 20, 1),
    title: text(row.title ?? "", 200),
    hours,
    grade: row.grade == null ? null : text(row.grade, 8),
    term: row.term == null ? null : term(row.term),
    status: oneOf(row.status, STATUSES),
    origin: oneOf(row.origin, ORIGINS),
    excluded_from_gpa: row.excluded_from_gpa === true,
    superseded: row.superseded === true,
  };
}

export function fromFile(contents: string): SavedSession {
  let data: unknown;
  try {
    data = JSON.parse(contents);
  } catch {
    throw new SavedFileError("This is not a file saved by Gamecock Planner.");
  }
  if (typeof data !== "object" || data === null || !("format" in data) || data.format !== FORMAT) {
    throw new SavedFileError("This is not a file saved by Gamecock Planner.");
  }
  const file = data as Record<string, unknown>;
  if (file.version !== VERSION) {
    throw new SavedFileError("This file was saved by a different version and cannot be opened.");
  }
  const records = list(file.records, MAX_RECORDS, record);
  if (new Set(records.map((row) => row.id)).size !== records.length) return fail();
  // Files saved before the planner existed have neither.
  const plan = file.plan == null ? null : list(file.plan, MAX_ITEMS, planItem);
  if (plan && new Set(plan.map((item) => item.id)).size !== plan.length) return fail();
  const year = file.year == null ? null : text(file.year, 9, 9);
  if (year && !/^20\d{2}-20\d{2}$/.test(year)) return fail();
  return {
    year,
    programIds: list(file.program_ids, MAX_PROGRAMS, (item) => text(item, 120, 1)),
    records,
    attested: list(file.attested, 50, (item) => text(item, 300, 1)),
    choices: list(file.choices, 50, (item) => text(item, 300, 1)),
    reviewed: list(file.reviewed, 1000, (item) => text(item, 100, 1)),
    preferences: file.preferences == null ? null : preferences(file.preferences),
    plan,
  };
}
