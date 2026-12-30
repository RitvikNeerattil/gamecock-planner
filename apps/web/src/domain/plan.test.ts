import { expect, test } from "vitest";

import { planned, plannedTerm, planResult, record } from "../testing";
import {
  checkRequest, defaultPreferences, detailsOf, itemsOf, newItemId, openTerms, problemCount,
  shownTerms, startOptions, termRange, toPlacement, waysOut, type PlanItem,
} from "./plan";

const preferences = {
  start_term: "Spring 2027", max_hours: 16, include_summers: false, max_summer_hours: 6,
  max_terms: 3, locked_terms: [],
};
const item = (id: string, change: Partial<PlanItem> = {}): PlanItem => ({
  id, course: "CSCE 146", requirement: null, label: "CSCE 146", hours: 4, term: "Spring 2027",
  locked: false, ...change,
});

test("terms skip summers unless wanted, but keep a summer the plan starts in", () => {
  expect(termRange(preferences)).toEqual(["Spring 2027", "Fall 2027", "Spring 2028"]);
  expect(termRange({ ...preferences, include_summers: true }))
    .toEqual(["Spring 2027", "Summer 2027", "Fall 2027"]);
  expect(termRange({ ...preferences, start_term: "Summer 2027" }))
    .toEqual(["Summer 2027", "Fall 2027", "Spring 2028"]);
});

test("the board ends at the last item, and moves can go further or stay outside the range", () => {
  const items = [item("p1", { term: "Fall 2026" }), item("p2", { term: "Fall 2027" })];
  expect(shownTerms(items, preferences)).toEqual(["Fall 2026", "Spring 2027", "Fall 2027"]);
  expect(openTerms(items, preferences))
    .toEqual(["Fall 2026", "Spring 2027", "Fall 2027", "Spring 2028"]);
  expect(shownTerms([], preferences)).toEqual([]);
});

test.each([
  ["2026-12-29", "Spring 2027"], ["2027-01-05", "Spring 2027"], ["2027-02-10", "Fall 2027"],
  ["2027-08-20", "Fall 2027"], ["2027-09-01", "Spring 2028"],
])("on %s planning starts in %s", (day, term) => {
  expect(defaultPreferences([], new Date(`${day}T12:00`)).start_term).toBe(term);
});

test("planning starts after the courses in progress, and not in a summer", () => {
  const running = record({ status: "in_progress", grade: null, term: "Spring 2027" });
  const { start_term } = defaultPreferences([record(), running], new Date("2026-12-29T12:00"));
  expect(start_term).toBe("Fall 2027");
  expect(startOptions("Fall 2027", "Spring 2020")).toEqual(
    expect.arrayContaining(["Spring 2020", "Fall 2026", "Fall 2027", "Fall 2030"]),
  );
});

test("an answer becomes editable items, and those the same placements again", () => {
  const result = planResult({ terms: [
    plannedTerm("Fall 2027", [
      planned("CSCE 146", { hours: 4, locked: true }),
      planned("Core AIU", { requirement: "alpha/core-aiu" }),
    ]),
  ] });
  const items = itemsOf(result);
  expect(items.map(({ id, locked }) => [id, locked])).toEqual([["p1", true], ["p2", false]]);
  expect(items.map(toPlacement)).toEqual([
    { course: "CSCE 146", term: "Fall 2027" },
    { requirement: "alpha/core-aiu", hours: 3, term: "Fall 2027" },
  ]);
  expect(newItemId(items.slice(1))).toBe("p3");
});

test("locks do not change what is checked", () => {
  const audit = { year: "2026-2027", program_ids: ["alpha"], records: [], attested: [], choices: [] };
  expect(checkRequest(audit, preferences, [item("p1")]))
    .toEqual(checkRequest(
      audit, { ...preferences, locked_terms: ["Fall 2027"] }, [item("p9", { locked: true })],
    ));
});

test("answers are matched to items by content, and an old term's problems are marked", () => {
  const choice = { course: null, requirement: "alpha/free", label: "Free" };
  const items = [
    item("a", { term: "Fall 2027" }), item("b", choice), item("c", choice),
    item("d", { ...choice, hours: 1 }), item("new", { course: "MATH 141" }),
  ];
  const details = detailsOf(items, planResult({ terms: [
    plannedTerm("Spring 2027", [
      planned("CSCE 146", { problems: ["Missing prerequisite."] }),
      planned("Free", { requirement: "alpha/free", hours: 4, problems: ["first"] }),
      planned("Free", { requirement: "alpha/free", hours: 4, problems: ["second"] }),
      planned("Free", { requirement: "alpha/free", hours: 1 }),
    ]),
  ] }));
  expect(details.get("a")?.current).toBe(false);
  expect(["b", "c"].map((id) => details.get(id)?.item.problems[0])).toEqual(["first", "second"]);
  expect(details.get("d")).toMatchObject({ current: true, item: { hours: 1 } });
  expect(details.has("new")).toBe(false);
});

test("each kind of blocker leads to something the student can change", () => {
  const ways = waysOut([
    "Finish in 3 terms, from Spring 2027 to Spring 2028", "CSCE 146 is locked in Spring 2027",
    "At most 16 hours in a fall or spring term", "At most 6 hours in a summer term",
    "Fall 2027 is locked",
  ], preferences);
  expect(ways).toHaveLength(6);
  expect(waysOut(["GEOL 500 is offered only in summer, and this plan has no summer terms"], preferences))
    .toEqual(["Use summer terms."]);
  expect(waysOut([
    "Finish in 1 term, from A to B",
    "GEOL 500 is offered only in summer, and this plan has no summer terms",
  ], { ...preferences, max_terms: 1, include_summers: true })).toEqual(["Allow more terms."]);
  expect(waysOut(["Finish in 18 terms, from A to B"], {
    ...preferences, max_terms: 18, include_summers: true,
  })).toEqual([expect.stringContaining("ask your advisor")]);
});

test("problems are counted once for each item and term", () => {
  expect(problemCount(planResult({ terms: [
    plannedTerm("Fall 2027", [planned("A", { problems: ["1", "2"] }), planned("B")], ["Too full."]),
  ] }))).toBe(2);
});
