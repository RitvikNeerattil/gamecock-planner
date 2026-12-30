import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "vitest";

import type { CourseRecord, ParsedTranscript } from "../api/types";
import { classify } from "./grades";
import { computeTotals, totalsMatch } from "./totals";

// The API's own hand-worked transcripts. If the two copies of the grade rules drift, this fails.
const directory = join(process.cwd(), "../api/tests/fixtures/transcripts");
const fixtures = readdirSync(directory)
  .filter((name) => name.endsWith(".json"))
  .map((name) => {
    const { expected } = JSON.parse(readFileSync(join(directory, name), "utf8"));
    return { name, expected: (expected ?? {}) as Partial<ParsedTranscript> };
  })
  // The fixture that is not a transcript expects an error, not records.
  .filter(({ expected }) => expected.records);

test("there are fixtures to check against", () => {
  expect(fixtures.length).toBeGreaterThan(10);
});

test.each(fixtures)("$name: totals agree with the API", ({ expected }) => {
  const totals = computeTotals(expected.records!);
  const { gpa, ...hours } = expected.computed!;
  expect(totals).toMatchObject(hours);
  if (gpa == null) expect(totals.gpa).toBeNull();
  else expect(totals.gpa).toBeCloseTo(gpa, 2);
});

test.each(fixtures)("$name: grades are classified like the API", ({ expected }) => {
  for (const row of expected.records!) {
    if (row.status !== "in_progress") {
      expect([row.code, classify(row.grade ?? "", row.origin)]).toEqual([row.code, row.status]);
    }
  }
});

test.each([
  ["TD+", "transfer", "no_credit"], ["TW", "transfer", "withdrawn"], ["CR", "exam", "completed"],
  ["CR", "usc", "unresolved"], ["D", "usc", "completed"], ["D", "transfer", "no_credit"],
  ["s", "usc", "completed"], ["EX", "transfer", "unresolved"], ["", "usc", "unresolved"],
] as const)("grade %s from %s is %s", (grade, origin, status) => {
  expect(classify(grade, origin)).toBe(status);
});

test("a superseded attempt keeps its GPA effect and loses its hours", () => {
  const row = (id: string, grade: string, superseded: boolean): CourseRecord => ({
    id, code: "CSCE 145", title: "", hours: 4, grade, term: null, status: "completed",
    origin: "usc", excluded_from_gpa: false, superseded,
  });
  expect(computeTotals([row("a", "D", true), row("b", "A", false)])).toEqual({
    attempted: 8, earned: 4, gpa_hours: 8, quality_points: 20, gpa: 2.5,
  });
});

test("printed totals: rounded or cut GPAs match, other differences do not", () => {
  const computed = { attempted: 28, earned: 28, gpa_hours: 28, quality_points: 68.5, gpa: 68.5 / 28 };
  expect(totalsMatch(computed, {})).toBeNull();
  for (const gpa of [2.44, 2.45, 2.446, 2.4464]) {
    expect(totalsMatch(computed, { earned: 28, gpa })).toBe(true);
  }
  expect(totalsMatch(computed, { gpa: 2.5 })).toBe(false);
  expect(totalsMatch(computed, { earned: 25, gpa: 2.45 })).toBe(false);
  // A transcript with no graded hours prints 0.00 where we have no GPA.
  expect(totalsMatch(computeTotals([]), { earned: 0, gpa: 0 })).toBe(true);
});
