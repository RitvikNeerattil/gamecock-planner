import { expect, test } from "vitest";

import type { CourseRecord } from "../api/types";
import { rowIssues } from "../domain/issues";
import { fromFile, SavedFileError, toFile } from "./file";
import {
  emptySession, hasUnsavedWork, newRecordId, sessionReducer, type SessionAction,
} from "./state";

const run = (...actions: SessionAction[]) => actions.reduce(sessionReducer, emptySession);

export const row = (change: Partial<CourseRecord> = {}): CourseRecord => ({
  id: "r1", code: "CSCE 145", title: "Algorithmic Design I", hours: 4, grade: "A",
  term: "Fall 2025", status: "completed", origin: "usc", excluded_from_gpa: false,
  superseded: false, ...change,
});

test("changing the year clears what belongs to the old catalog", () => {
  const session = run(
    { type: "year-chosen", year: "2026-2027" },
    { type: "program-toggled", id: "alpha", year: "2026-2027" },
    { type: "attested", key: "alpha/placement", value: true },
    { type: "choice-made", siblings: ["alpha/a", "alpha/b"], key: "alpha/a" },
    { type: "record-saved", record: row() },
    { type: "year-chosen", year: "2027-2028" },
  );
  expect(session).toMatchObject({ programIds: [], attested: [], choices: [] });
  expect(session.records).toHaveLength(1);
});

test("removing a program drops only its own confirmations and choices", () => {
  const session = run(
    { type: "program-toggled", id: "alpha", year: "2026-2027" },
    { type: "program-toggled", id: "alpha-minor", year: "2026-2027" },
    { type: "attested", key: "alpha/x", value: true },
    { type: "attested", key: "alpha-minor/x", value: true },
    { type: "program-toggled", id: "alpha", year: "2026-2027" },
  );
  expect(session.attested).toEqual(["alpha-minor/x"]);
});

test("a choice replaces its siblings and can be cleared", () => {
  const siblings = ["p/a", "p/b"];
  const chosen = run(
    { type: "choice-made", siblings, key: "p/a" },
    { type: "choice-made", siblings: ["p/c"], key: "p/c" },
    { type: "choice-made", siblings, key: "p/b" },
  );
  expect(chosen.choices).toEqual(["p/c", "p/b"]);
  expect(sessionReducer(chosen, { type: "choice-made", siblings, key: null }).choices)
    .toEqual(["p/c"]);
});

test("a removed course can be put back where it was", () => {
  const records = [row(), row({ id: "r2" }), row({ id: "r3" })];
  const start = run(...records.map((record) => ({ type: "record-saved", record }) as const));
  const removed = sessionReducer(start, { type: "record-removed", id: "r2" });
  const restored = sessionReducer(removed, { type: "record-restored", record: records[1]!, index: 1 });
  expect(restored.records).toEqual(records);
  expect(newRecordId([row({ id: "m2" })])).toBe("m3");
});

test("work counts as saved until the next change", () => {
  let session = run({ type: "record-saved", record: row() });
  expect(hasUnsavedWork(session)).toBe(true);
  session = sessionReducer(session, { type: "file-saved" });
  expect(hasUnsavedWork(session)).toBe(false);
  session = sessionReducer(session, { type: "record-removed", id: "r1" });
  expect(hasUnsavedWork(session)).toBe(false);
  session = sessionReducer(session, { type: "record-saved", record: row() });
  expect(hasUnsavedWork(session)).toBe(true);
  expect(sessionReducer(session, { type: "reset" })).toBe(emptySession);
});

test("a saved file opens to the same session, without unknown fields", () => {
  const session = run(
    { type: "record-saved", record: row() },
    { type: "year-chosen", year: "2026-2027" },
    { type: "program-toggled", id: "alpha", year: "2026-2027" },
    { type: "attested", key: "alpha/x", value: true },
    { type: "issue-reviewed", recordId: "r1", code: "possible-repeat" },
  );
  const data = JSON.parse(toFile(session));
  data.records[0].student_name = "Example McFictional";
  const opened = run({ type: "file-opened", saved: fromFile(JSON.stringify(data)) });
  const { records, year, programIds, attested, choices, reviewed } = session;
  expect(opened).toMatchObject({ records, year, programIds, attested, choices, reviewed });
  expect(JSON.stringify(opened)).not.toContain("McFictional");
  expect(hasUnsavedWork(opened)).toBe(false);
});

test.each([
  ["not JSON", "transcript"],
  ["another file", "{}"],
  ["another version", '{"format":"gamecock-planner","version":9}'],
  ["no lists", '{"format":"gamecock-planner","version":1}'],
  ["a bad record", JSON.stringify({
    ...JSON.parse(toFile(emptySession)), records: [{ ...row(), status: "excellent" }],
  })],
  ["a repeated id", JSON.stringify({ ...JSON.parse(toFile(emptySession)), records: [row(), row()] })],
])("rejects %s", (_name, contents) => {
  expect(() => fromFile(contents)).toThrow(SavedFileError);
});

test("row notices follow the data and stop once reviewed", () => {
  const records = [
    row({ grade: "D", term: "Fall 2023" }),
    row({ id: "r2", grade: "A", term: "Spring 2024" }),
    row({ id: "r3", code: "MATH 1XX", origin: "transfer", grade: "EX", status: "unresolved" }),
    row({ id: "r4", code: "MATH 1XX", origin: "transfer", grade: "TA", term: null }),
  ];
  const codes = (reviewed: string[] = []) =>
    [...rowIssues(records, [], reviewed)].map(([id, list]) => [id, list.map((i) => i.code)]);
  expect(codes()).toEqual([
    ["r1", ["possible-repeat"]], ["r3", ["unknown-grade"]], ["r4", ["missing-term"]],
  ]);
  expect(codes(["r1/possible-repeat", "r4/missing-term"])).toEqual([["r3", ["unknown-grade"]]]);
  records.reverse();
  expect(rowIssues(records, [], []).get("r1")?.[0]?.later?.id).toBe("r2");
});
