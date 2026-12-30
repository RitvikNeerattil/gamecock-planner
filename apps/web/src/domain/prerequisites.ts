import type { PrereqExpr } from "../api/types";

type Leaf = Extract<PrereqExpr, { op: "course" | "range" | "other" }>;
export type PrereqGroup = Extract<PrereqExpr, { op: "all" | "any" }>;

export function isGroup(expr: PrereqExpr): expr is PrereqGroup {
  return expr.op === "all" || expr.op === "any";
}

/** One condition in plain words, such as "CSCE 145 with C or better". */
export function describeLeaf(leaf: Leaf): string {
  if (leaf.op === "other") return leaf.text;
  let text: string;
  if (leaf.op === "course") text = leaf.course;
  else {
    const { subject, min_number: min, max_number: max } = leaf.range;
    text = `${subject ? `${subject} ` : "any course numbered "}${min}${max === 999 ? " or higher" : ` to ${max}`}`;
  }
  if (leaf.min_grade) text += ` with ${leaf.min_grade} or better`;
  if (leaf.concurrent) text += ", also in the same term";
  return text;
}
