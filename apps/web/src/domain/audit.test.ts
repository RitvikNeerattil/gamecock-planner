import { describe, expect, test } from "vitest";

import { node, programAudit, record } from "../testing";
import {
  advisorItems, hoursLeft, keysInside, pickablePaths, readableWarning, sectionsOf, sectionStatus, splitOptions,
  withoutWrappers,
} from "./audit";

const done = { status: "complete", hours_applied: 3 } as const;
const ids = (nodes: { id: string }[]) => nodes.map(({ id }) => id);

test("a settled choice puts the options nobody needs away", () => {
  const group = node("group", {
    type: "any", status: "complete", children: [node("a"), node("b", done), node("c")],
  });
  const { shown, more, reason } = splitOptions(group, "alpha", []);
  expect([ids(shown), ids(more), reason]).toEqual([["b"], ["a", "c"], "settled"]);
});

test("a picked option hides its siblings, and a long list opens on demand", () => {
  const group = node("group", { type: "any", children: [node("a"), node("b")] });
  const picked = splitOptions(group, "alpha", ["alpha/a", "beta/b"]);
  expect([ids(picked.shown), ids(picked.more), picked.reason]).toEqual([["a"], ["b"], "picked"]);
  const long = node("long", {
    type: "any", children: Array.from({ length: 9 }, (_, i) => node(`o${i}`, i === 4 ? done : {})),
  });
  expect(ids(splitOptions(long, "alpha", []).shown)).toEqual(["o4"]);
  expect(splitOptions(group, "alpha", []).more).toEqual([]);
});

test("hours left sum the parts of a block and skip optional, reused and finished ones", () => {
  const block = node("block", {
    hours_required: 10, children: [
      node("electives", { type: "credits", hours_required: 57, hours_applied: 7 }),
      node("extra", { type: "course", hours_required: 3, optional: true }),
      node("reused", { children: [node("x", { type: "course", hours_required: 3 })] }),
      node("done", { ...done, type: "course", hours_required: 4 }),
    ],
  });
  expect(hoursLeft(block)).toBe(50);
});

test("only whole paths can be picked, never single courses", () => {
  const path = (id: string) => node(id, { children: [node(`${id}-1`, { type: "course" })] });
  const course = node("c", { type: "course" });
  const paths = node("p", {
    type: "any", children: [path("a"), path("b"), node("q", { type: "attest" })],
  });
  expect(ids(pickablePaths(paths))).toEqual(["a", "b"]);
  expect(pickablePaths({ ...paths, children: [path("a"), course] })).toEqual([]);
  expect(pickablePaths(path("a"))).toEqual([]);
});

test("changing a path also drops the picks inside the others", () => {
  const inner = node("emphasis", { type: "any", children: [node("strings"), node("winds")] });
  const paths = node("p", { type: "any", children: [node("a", { children: [inner] }), node("b")] });
  expect(keysInside(paths, "x")).toEqual(["x/a", "x/emphasis", "x/strings", "x/winds", "x/b"]);
});

test("a wrapper keeps its name and takes the part's rule and id", () => {
  const inner = node("inner", { type: "credits", label: "Core GHS", remaining: "Take 3 more hours." });
  expect(withoutWrappers(node("outer", { label: "GHS", children: [inner] })))
    .toMatchObject({ id: "inner", label: "GHS", type: "credits" });
  const noted = node("outer", { note: "Read this.", children: [inner] });
  expect(withoutWrappers(noted)).toBe(noted);
});

test("sections follow the component, not the order in the file", () => {
  const program = programAudit({ requirements: [
    node("major-block", { label: "Major Requirements", hours_required: 3, children: [
      node("c", { type: "course", hours_required: 3 }),
    ] }),
    node("reuse", { type: "count", hours_required: 3 }),
    node("core", { component: "carolina_core", ...done }),
  ] });
  const sections = sectionsOf(program);
  expect(sections.map((section) => section.title)).toEqual(["Carolina Core", "Major requirements"]);
  expect(ids(sections[1]!.nodes)).toEqual(["c", "reuse"]);
  expect(sections[1]!.hoursLeft).toBe(3);
  expect(sections.map(sectionStatus)).toEqual(["complete", "not_started"]);
});

describe("advisor items", () => {
  test("list manual rules, substitutions and undecided hours, but not unused options", () => {
    const manual = (id: string) => node(id, {
      type: "manual", status: "needs_review", remaining: `Needs advisor review. Reason ${id}.`,
    });
    const items = advisorItems(programAudit({
      requirements: [
        node("root", { status: "partial", children: [
          manual("m1"),
          node("settled", { type: "any", status: "complete", children: [
            manual("m2"),
            node("swap", { ...done, used_fallback: true, applied: [{
              record_id: "r1", code: "STAT 512", hours: 3, counts_for_hours: true,
              in_progress: false,
            }] }),
          ] }),
        ] }),
      ],
      hours: [{ label: "Last 25%", required: 30, earned: 0, in_progress: 0, met: null }],
    }), []);
    expect(items.map((item) => item.label)).toEqual(["m1", "swap", "Last 25%"]);
    expect(items[0]!.text).toBe("Reason m1.");
    expect(items[1]!.text).toContain("STAT 512");
  });

  test("include an option in use while the choice is still open", () => {
    const applied = [{
      record_id: "r1", code: "STAT 512", hours: 3, counts_for_hours: true, in_progress: false,
    }];
    const items = advisorItems(programAudit({
      requirements: [node("two", { type: "any", status: "partial", children: [
        node("swap", { ...done, used_fallback: true, applied }),
        node("unused", { type: "manual", status: "needs_review" }),
        node("open", { type: "course" }),
      ] })],
    }), []);
    expect(items.map((item) => item.label)).toEqual(["swap"]);
  });
});

test("warnings name the course instead of the record id", () => {
  const text = "Record r1: Superseded attempt. No degree credit applied.";
  expect(readableWarning(text, [record()]))
    .toBe("CSCE 145, Fall 2025: Superseded attempt. No degree credit applied.");
  expect(readableWarning(text, [])).toBe(text);
});

test("an undecided GPA is an advisor item once an advisor can settle it", () => {
  const rule = { label: "Program GPA", minimum: 2, met: null };
  const labels = (status: "partial" | "needs_review", actual: number | null) =>
    advisorItems(programAudit({ status, gpa: [{ ...rule, actual }] }), []);
  expect(labels("partial", null)).toEqual([]);
  expect(labels("partial", 1.95)).toEqual([{
    label: "Program GPA",
    text: "Ask which courses count toward it. Without them it is 1.95. The minimum is 2.00.",
  }]);
  expect(labels("needs_review", null)[0]!.text).toContain("None of your graded courses");
});
