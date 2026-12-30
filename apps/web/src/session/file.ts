/** The JSON file a student can save and open again. It has no field for a name or an ID. */
import type { CourseRecord, Origin, RecordStatus } from "../api/types";
import { isTerm } from "../domain/courses";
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

function record(value: unknown): CourseRecord {
  if (typeof value !== "object" || value === null) return fail();
  const row = value as Record<string, unknown>;
  const { hours, term } = row;
  if (typeof hours !== "number" || !(hours >= 0 && hours <= 200)) return fail();
  if (term != null && (typeof term !== "string" || !isTerm(term))) return fail();
  // Copy known fields only, so nothing else in the file reaches the page or the server.
  return {
    id: text(row.id, 40, 1),
    code: text(row.code, 20, 1),
    title: text(row.title ?? "", 200),
    hours,
    grade: row.grade == null ? null : text(row.grade, 8),
    term: term ?? null,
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
  const year = file.year == null ? null : text(file.year, 9, 9);
  if (year && !/^20\d{2}-20\d{2}$/.test(year)) return fail();
  return {
    year,
    programIds: list(file.program_ids, MAX_PROGRAMS, (item) => text(item, 120, 1)),
    records,
    attested: list(file.attested, 50, (item) => text(item, 300, 1)),
    choices: list(file.choices, 50, (item) => text(item, 300, 1)),
    reviewed: list(file.reviewed, 1000, (item) => text(item, 100, 1)),
  };
}
