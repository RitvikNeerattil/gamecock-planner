import type {
  AuditRequest, CourseRecord, Placement, PlanCheckRequest, PlannedItem, PlanPreferences, PlanResult,
} from "../api/types";
import type { IconName } from "../ui/icons";
import type { Tone } from "../ui/parts";
import { SEASONS, termOrder } from "./courses";

/** One course or open choice in the student's plan. Exactly one of the first two is set. */
export interface PlanItem {
  id: string;
  course: string | null;
  /** The requirement an open choice stands for, as `program-id/node-id`. */
  requirement: string | null;
  label: string;
  /** Null for a course the student typed, until the server has looked it up. */
  hours: number | null;
  term: string;
  locked: boolean;
}

/** The API's limits. */
export const MAX_ITEMS = 120;
export const MAX_LOCKS = 80;
export const HOURS_RANGE = { min: 3, max: 21 };
export const SUMMER_HOURS_RANGE = { min: 1, max: 18 };
export const TERMS_RANGE = { min: 1, max: 18 };

// ---- Terms ----

function termAt(order: number): string {
  return `${SEASONS[order % 3]} ${Math.floor(order / 3)}`;
}

const isSummer = (term: string) => term.startsWith("Summer");

export function inOrder(terms: Iterable<string>): string[] {
  return [...new Set(terms)].sort((a, b) => termOrder(a)! - termOrder(b)!);
}

/** The same terms the API may use. A summer the student starts in is kept. */
export function termRange(preferences: PlanPreferences): string[] {
  const terms: string[] = [];
  for (let order = termOrder(preferences.start_term)!; terms.length < preferences.max_terms; order += 1) {
    const term = termAt(order);
    if (term === preferences.start_term || preferences.include_summers || !isSummer(term)) {
      terms.push(term);
    }
  }
  return terms;
}

/** From the start of the plan to its last item or locked term, empty terms included. */
export function shownTerms(items: readonly PlanItem[], preferences: PlanPreferences): string[] {
  const range = termRange(preferences);
  const used = inOrder([
    ...items.map((item) => item.term),
    ...preferences.locked_terms.filter((term) => range.includes(term)),
  ]);
  if (!used.length) return [];
  const last = termOrder(used.at(-1))!;
  return inOrder([...range.filter((term) => termOrder(term)! <= last), ...used]);
}

/** Terms an item can go to: all the plan may use, and any other that already holds something. */
export function openTerms(items: readonly PlanItem[], preferences: PlanPreferences): string[] {
  return inOrder([...termRange(preferences), ...items.map((item) => item.term)]);
}

/** The next fall or spring that has not begun and comes after every course in progress. */
export function defaultPreferences(records: readonly CourseRecord[], today: Date): PlanPreferences {
  const month = today.getMonth();
  const year = today.getFullYear();
  let order = month === 0 ? year * 3 : month < 8 ? year * 3 + 2 : (year + 1) * 3;
  for (const record of records) {
    if (record.status === "in_progress") order = Math.max(order, (termOrder(record.term) ?? 0) + 1);
  }
  if (isSummer(termAt(order))) order += 1;
  return {
    start_term: termAt(order), max_hours: 16, include_summers: false, max_summer_hours: 6,
    max_terms: 12, locked_terms: [],
  };
}

export function startOptions(suggested: string, chosen: string): string[] {
  const first = termOrder(suggested)! - 3;
  return inOrder([...Array.from({ length: 13 }, (_, index) => termAt(first + index)), chosen]);
}

// ---- Requests and answers ----

export function toPlacement(item: PlanItem): Placement {
  return item.course === null
    ? { requirement: item.requirement, hours: item.hours, term: item.term }
    : { course: item.course, term: item.term };
}

export function checkRequest(
  audit: AuditRequest, preferences: PlanPreferences, items: readonly PlanItem[],
): PlanCheckRequest {
  // Locks matter only when a plan is built, so changing one needs no new check.
  return {
    audit, preferences: { ...preferences, locked_terms: [] }, placements: items.map(toPlacement),
  };
}

export function itemsOf(result: PlanResult): PlanItem[] {
  return result.terms
    .flatMap(({ term, items }) => items.map((item) => ({ term, item })))
    .map(({ term, item }, index) => ({
      id: `p${index + 1}`,
      course: item.course ?? null,
      requirement: item.course ? null : (item.requirement ?? null),
      label: item.label,
      hours: item.hours,
      term,
      locked: item.locked,
    }));
}

export function newItemId(items: readonly PlanItem[]): string {
  const used = new Set(items.map((item) => item.id));
  let n = items.length + 1;
  while (used.has(`p${n}`)) n += 1;
  return `p${n}`;
}

export interface ItemDetail {
  item: PlannedItem;
  /** False when the answer is about another term, so its problems no longer apply. */
  current: boolean;
}

/**
 * The API sorts each term and knows no ids, so an answer is matched by content. Equal items in one
 * term are interchangeable. While a move is being checked, the item keeps its older details.
 */
export function detailsOf(
  items: readonly PlanItem[], result: PlanResult | undefined,
): Map<string, ItemDetail> {
  const found = new Map<string, ItemDetail>();
  const left = (result?.terms ?? []).flatMap(({ term, items: planned }) =>
    planned.map((item) => ({ term, item })));
  const claim = (item: PlanItem, sameTerm: boolean) => {
    const index = left.findIndex(({ term, item: planned }) =>
      (term === item.term) === sameTerm &&
      (item.course === null
        ? !planned.course && planned.requirement === item.requirement && planned.hours === item.hours
        : planned.course === item.course));
    if (index >= 0) found.set(item.id, { item: left.splice(index, 1)[0]!.item, current: sameTerm });
  };
  items.forEach((item) => claim(item, true));
  items.filter((item) => !found.has(item.id)).forEach((item) => claim(item, false));
  return found;
}

// ---- Words ----

interface OutcomeLook {
  tone: Tone;
  icon: IconName;
  title: string;
  text: string;
}

export const OUTCOME: Record<PlanResult["outcome"], OutcomeLook> = {
  complete: {
    tone: "ok", icon: "check", title: "This plan covers everything",
    text: "Every requirement has a place, and we found nothing left to confirm.",
  },
  conditional: {
    tone: "review", icon: "advisor", title: "This plan works once you settle a few points",
    text: "Every requirement has a place. The points below are yours or your advisor’s to decide.",
  },
  needs_changes: {
    tone: "error", icon: "warning", title: "This plan needs changes",
    text: "Something does not fit, or a requirement has no place yet.",
  },
  infeasible: {
    tone: "error", icon: "warning", title: "No plan fits these settings",
    text: "This is what stands in the way:",
  },
  search_limit: {
    tone: "review", icon: "hourglass", title: "We ran out of time before finding a plan",
    text: "That does not mean there is none. Allow more hours or more terms, lock fewer items, or choose fewer programs, and try again.",
  },
};

export const PREREQUISITES: Record<PlannedItem["prerequisites"], string> = {
  confirmed: "Prerequisites met",
  conditional: "Prerequisites met once you pass earlier courses",
  unresolved: "Confirm the prerequisites",
  unmet: "Prerequisites missing",
};

export const OFFERING: Record<PlannedItem["offering"], string> = {
  matches: "Offered in this season",
  unknown: "Offering unknown",
  conflict: "Not offered in this season",
};

/** What the student can change, from the settings the API names as conflicting. */
export function waysOut(blockers: readonly string[], preferences: PlanPreferences): string[] {
  const has = (pattern: RegExp) => blockers.some((blocker) => pattern.test(blocker));
  const ways: string[] = [];
  if (has(/ is locked in /)) ways.push("Unlock or move one of the locked items.");
  if (has(/^\w+ \d{4} is locked$/)) ways.push("Unlock one of the locked terms.");
  if (has(/^At most .*fall or spring/)) ways.push("Allow more hours in a term.");
  if (has(/^At most .*summer/)) ways.push("Allow more hours in a summer.");
  if (has(/^Finish in /)) {
    if (preferences.max_terms < TERMS_RANGE.max) ways.push("Allow more terms.");
    if (!preferences.include_summers) ways.push("Use summer terms.");
  }
  if (has(/ is offered only in summer/) && !ways.includes("Use summer terms.")) {
    ways.push("Use summer terms.");
  }
  return ways.length ? ways : ["Choose other programs or options, or ask your advisor."];
}

/** How many items or terms the plan has something wrong with. */
export function problemCount(result: PlanResult): number {
  return result.terms.reduce((sum, term) =>
    sum + (term.problems.length ? 1 : 0) +
    term.items.filter((item) => item.problems.length > 0).length, 0);
}
