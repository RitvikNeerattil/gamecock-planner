import { expect, test } from "vitest";

import type { GraphEdge } from "../api/types";
import { graphNode, program } from "../testing";
import { chainOf, filterNodes, layout, NO_FILTER, NODE_HEIGHT, unlocks } from "./graph";
import { describeLeaf } from "./prerequisites";
import { conflicts, searchPrograms } from "./programs";

const edge = (source: string, target: string, change: Partial<GraphEdge> = {}): GraphEdge => ({
  source, target, group: `${target}#1`, min_grade: null, concurrent: false,
  kind: "prerequisite", ...change,
});
const nodes = [
  graphNode("AAAA 101"), graphNode("AAAA 102", { depth: 1, status: "locked" }),
  graphNode("AAAA 103", { depth: 2, status: "locked", required: false }),
  graphNode("BBBB 101", { program_ids: ["beta"], aliases: ["CCCC 101"] }),
  graphNode("BBBB 102", { depth: 1 }), graphNode("DDDD 101", { depth: 0 }),
];
const edges = [
  edge("AAAA 101", "AAAA 102"), edge("AAAA 102", "AAAA 103"), edge("BBBB 101", "BBBB 102"),
  edge("AAAA 101", "BBBB 102", { kind: "corequisite" }),
];
const codes = (list: { code: string }[]) => list.map(({ code }) => code);

test("filters combine, and search knows cross-listed codes and missing spaces", () => {
  const find = (change: object) => codes(filterNodes(nodes, { ...NO_FILTER, ...change }));
  expect(find({ query: "cccc 101" })).toEqual(["BBBB 101"]);
  expect(find({ query: "aaaa102" })).toEqual(["AAAA 102"]);
  expect(find({ status: "locked", requiredOnly: true })).toEqual(["AAAA 102"]);
  expect(find({ programId: "beta" })).toEqual(["BBBB 101"]);
});

test("a chain runs both ways but not sideways, and survives a cycle", () => {
  expect([...chainOf(edges, "AAAA 102")].toSorted()).toEqual(["AAAA 101", "AAAA 102", "AAAA 103"]);
  expect(chainOf([edge("X", "Y"), edge("Y", "X")], "X")).toEqual(new Set(["X", "Y"]));
  expect(unlocks({ nodes, edges, lists: [] }, "AAAA 101")).toEqual(["AAAA 102"]);
});

test("the layout has a column per depth, no overlaps, and is repeatable", () => {
  const first = layout(nodes, edges);
  expect(layout(nodes.toReversed(), edges)).toEqual(first);
  expect(first.size).toBe(nodes.length);
  expect(first.get("AAAA 102")!.x).toBe(first.get("BBBB 102")!.x);
  expect(first.get("AAAA 101")!.x).toBeLessThan(first.get("AAAA 102")!.x);
  const spots = [...first.values()];
  spots.forEach((a, i) => spots.slice(i + 1).forEach((b) =>
    expect(a.x !== b.x || Math.abs(a.y - b.y) >= NODE_HEIGHT).toBe(true)));
  expect(layout([], [])).toEqual(new Map());
});

test("printed conditions read as sentences", () => {
  expect(describeLeaf({ op: "course", course: "CSCE 145", min_grade: "C", concurrent: true }))
    .toBe("CSCE 145 with C or better, also in the same term");
  expect(describeLeaf({
    op: "range", range: { subject: "MATH", min_number: 111, max_number: 999 }, concurrent: false,
  })).toBe("MATH 111 or higher");
});

test("either program can state that two may not be combined", () => {
  const minor = program("minor", { excluded_with: ["major"], kind: "minor" });
  const major = program("major");
  expect(conflicts(major, [minor])).toEqual([minor]);
  expect(conflicts(minor, [major, minor])).toEqual([major]);
  expect(searchPrograms([major, minor], "tests MIN", "all")).toEqual([minor]);
  expect(searchPrograms([major, minor], "", "major")).toEqual([major]);
});
