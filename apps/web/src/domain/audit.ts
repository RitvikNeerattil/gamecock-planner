import type { AuditNode, AuditStatus, CourseRecord, ProgramAudit } from "../api/types";
import type { IconName } from "../ui/icons";
import type { Tone } from "../ui/parts";
import { describeRecord } from "./courses";

export interface StatusLook {
  label: string;
  tone: Tone;
  icon: IconName;
}

export const STATUS: Record<AuditStatus, StatusLook> = {
  complete: { label: "Met", tone: "ok", icon: "check" },
  in_progress: { label: "In progress", tone: "progress", icon: "clock" },
  partial: { label: "Remaining", tone: "plain", icon: "open" },
  not_started: { label: "Remaining", tone: "plain", icon: "open" },
  needs_review: { label: "Needs advisor review", tone: "review", icon: "advisor" },
  placeholder: { label: "Your choice", tone: "progress", icon: "choice" },
};

export function isDone(node: Pick<AuditNode, "status">): boolean {
  return node.status === "complete" || node.status === "in_progress";
}

/**
 * Hours still to take. A block sums its parts, because free electives grow to fill the degree
 * while the block prints only its published minimum. A block without hours reuses other courses.
 */
export function hoursLeft(node: AuditNode): number {
  if (isDone(node) || node.hours_required == null) return 0;
  if (node.type === "all") {
    return node.children.reduce((sum, child) => sum + (child.optional ? 0 : hoursLeft(child)), 0);
  }
  return Math.max(0, node.hours_required - node.hours_applied);
}

/**
 * A block with one part says the same thing twice. Keep the block's name and the part's rule.
 * The result has the part's id, which is the one confirmations and choices refer to.
 */
export function withoutWrappers(node: AuditNode): AuditNode {
  const [only] = node.children;
  if (node.type !== "all" || node.children.length !== 1 || node.note || node.used_fallback) {
    return node;
  }
  return withoutWrappers({
    ...only!, label: node.label, optional: node.optional || only!.optional,
  });
}

/** The key the audit uses for confirmations and choices. */
export function nodeKey(programId: string, node: Pick<AuditNode, "id">): string {
  return `${programId}/${node.id}`;
}

const SHORT_LIST = 6;

export interface Options {
  /** Children to show in the open. */
  shown: AuditNode[];
  /** Children behind a "more options" control. */
  more: AuditNode[];
  /** Why the rest is put away: the group is settled, one option is picked, or it is long. */
  reason: "settled" | "picked" | "long";
}

/** The keys of every part of a group, at any depth. */
export function keysInside(node: AuditNode, programId: string): string[] {
  return node.children.flatMap((child) => [nodeKey(programId, child), ...keysInside(child, programId)]);
}

/**
 * An `any` group lists every option, also the ones nobody needs any more. Marking those
 * "Remaining" would tell students to take courses they do not have to take.
 */
export function splitOptions(node: AuditNode, programId: string, choices: readonly string[]): Options {
  const all = node.children;
  if (node.type !== "any") return { shown: all, more: [], reason: "settled" };
  const started = all.filter((child) => isDone(child) || child.hours_applied > 0);
  const rest = all.filter((child) => !started.includes(child));
  if (isDone(node)) {
    const done = all.filter(isDone);
    return { shown: done, more: all.filter((child) => !done.includes(child)), reason: "settled" };
  }
  const picked = all.filter((child) => choices.includes(nodeKey(programId, child)));
  if (picked.length) {
    return { shown: picked, more: all.filter((child) => !picked.includes(child)), reason: "picked" };
  }
  return all.length > SHORT_LIST
    ? { shown: started, more: rest, reason: "long" }
    : { shown: [...started, ...rest], more: [], reason: "long" };
}

/**
 * Whole paths a student may pick between, such as a concentration. A plain list of courses is
 * left out: the student just takes one of them.
 */
export function pickablePaths(node: AuditNode): AuditNode[] {
  if (node.type !== "any") return [];
  const options = node.children.filter((child) => !child.optional);
  if (options.some((child) => child.type === "course")) return [];
  const paths = options.filter((child) => child.type !== "attest" && child.type !== "manual");
  return paths.length > 1 ? paths : [];
}

const COMPONENTS: [AuditNode["component"], string][] = [
  [null, "Before you start"],
  ["carolina_core", "Carolina Core"],
  ["college", "College requirements"],
  ["program", "Program requirements"],
  ["major", "Major requirements"],
  ["minor", "Minor requirements"],
  ["elective", "Electives"],
];

export interface Section {
  title: string;
  roots: AuditNode[];
  /** The rows to show: a root that only repeats the section title gives its parts instead. */
  nodes: AuditNode[];
  hoursLeft: number;
}

/** Top-level requirements grouped by component. Two majors keep their own Core sections. */
export function sectionsOf(program: ProgramAudit): Section[] {
  return COMPONENTS
    .map(([component, title]) => {
      const roots = program.requirements.filter((node) => node.component === component);
      const isTitle = (node: AuditNode) => node.type === "all" &&
        (roots.length === 1 || node.label.toLowerCase() === title.toLowerCase());
      const main = roots.filter(isTitle);
      return {
        title,
        roots,
        nodes: roots.flatMap((node) => (isTitle(node) ? node.children : [node])),
        // Other roots, such as Founding Documents, reuse courses and add no hours of their own.
        hoursLeft: (main.length ? main : roots).reduce((sum, node) => sum + hoursLeft(node), 0),
      };
    })
    .filter((section) => section.roots.length);
}

export function sectionStatus(section: Section): AuditStatus {
  const required = section.roots.filter((node) => !node.optional);
  const statuses = (required.length ? required : section.roots).map((node) => node.status);
  const has = (status: AuditStatus) => statuses.includes(status);
  if (has("partial") || has("not_started")) {
    return statuses.every((status) => status === "not_started") ? "not_started" : "partial";
  }
  if (has("needs_review")) return "needs_review";
  if (has("placeholder")) return "placeholder";
  return has("in_progress") ? "in_progress" : "complete";
}

/**
 * An undecided GPA rule is a question for an advisor when some course may or may not count, or
 * when nothing else is left to take. Before that it only means there are no grades yet.
 */
export function needsAdvisor(
  rule: ProgramAudit["gpa"][number], program: Pick<ProgramAudit, "status">,
): boolean {
  return rule.met === null && (rule.actual !== null || program.status === "needs_review");
}

export interface AdvisorItem {
  label: string;
  text: string;
}

const isStarted = (node: AuditNode): boolean =>
  node.applied.length > 0 || node.children.some(isStarted);

/** Rules only an advisor can settle, and substitutions they should confirm. */
export function advisorItems(program: ProgramAudit, choices: readonly string[]): AdvisorItem[] {
  const items: AdvisorItem[] = [];
  const visit = (node: AuditNode) => {
    if (node.optional) return;
    if (node.used_fallback) {
      items.push({
        label: node.label,
        text: `Confirm that ${node.applied.map((use) => use.code).join(", ") || "this option"} may be used as a substitute.`,
      });
    }
    const inside = items.length;
    if (node.type === "any") {
      const { shown, reason } = splitOptions(node, program.program_id, choices);
      if (isDone(node) || reason === "picked") shown.forEach(visit);
      else if (node.status === "needs_review") {
        node.children.filter((child) => child.status === "needs_review").forEach(visit);
      } else {
        // Still open, but an option in use can already hold a question.
        node.children.filter(isStarted).forEach(visit);
      }
    } else {
      node.children.forEach(visit);
    }
    if (node.status === "needs_review" && items.length === inside) {
      items.push({
        label: node.label,
        text: (node.remaining ?? node.note ?? "").replace(/^Needs advisor review\. /, ""),
      });
    }
  };
  program.requirements.forEach(visit);
  for (const rule of program.hours) {
    if (rule.met === null) {
      items.push({
        label: rule.label,
        text: `Ask whether you meet this rule. It needs ${rule.required} hours, and we cannot decide it from your courses.`,
      });
    }
  }
  for (const rule of program.gpa) {
    if (!needsAdvisor(rule, program)) continue;
    const needed = `The minimum is ${rule.minimum.toFixed(2)}.`;
    items.push({
      label: rule.label,
      text: rule.actual === null
        ? `None of your graded courses counts toward it. Ask whether you meet it. ${needed}`
        : `Ask which courses count toward it. Without them it is ${rule.actual.toFixed(2)}. ${needed}`,
    });
  }
  return items;
}

/** The API names records by id, because it never sees which row the student is looking at. */
export function readableWarning(warning: string, records: readonly CourseRecord[]): string {
  return warning.replace(/^Record ([^:]+): /, (match, id: string) => {
    const record = records.find((row) => row.id === id);
    return record ? `${describeRecord(record)}: ` : match;
  });
}
