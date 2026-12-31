/** Shared by the tests only. Every course and person here is made up. */
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import type {
  AuditNode, AuditResult, CourseDetail, CourseRecord, GraphNode, Meta, ParsedTranscript,
  PlannedItem, PlannedTerm, PlanResult, PrereqGraph, ProgramAudit, ProgramList, ProgramSummary,
} from "./api/types";
import { PlannerApp } from "./planner-app";

export const YEAR = "2026-2027";
const UPDATED = "2026-12-29T17:28:41Z";

export const record = (change: Partial<CourseRecord> = {}): CourseRecord => ({
  id: "r1", code: "CSCE 145", title: "Algorithmic Design I", hours: 4, grade: "A",
  term: "Fall 2025", status: "completed", origin: "usc", excluded_from_gpa: false,
  superseded: false, ...change,
});

export const transcript = (change: Partial<ParsedTranscript> = {}): ParsedTranscript => ({
  records: [record()], printed: {}, computed: {}, totals_match: null, issues: [], ...change,
});

export const program = (id: string, change: Partial<ProgramSummary> = {}): ProgramSummary => ({
  id, title: id, kind: "major", college: "College of Tests", excluded_with: [],
  trust: "ingested", bulletin_url: `https://academicbulletins.sc.edu/${id}/`, ...change,
});

export const node = (id: string, change: Partial<AuditNode> = {}): AuditNode => ({
  id, label: id, type: "all", component: "major", status: "not_started", optional: false,
  applied: [], hours_applied: 0, hours_required: null, remaining: null, suggestions: [],
  note: null, used_fallback: false, children: [], ...change,
});

export const programAudit = (change: Partial<ProgramAudit> = {}): ProgramAudit => ({
  program_id: "alpha", title: "Alpha, B.S.", kind: "major", status: "partial",
  trust: "ingested", trust_note: null, requirements: [], gpa: [], hours: [], overlays_used: 0,
  review_count: 0,
  sources: [{
    id: "s1", kind: "bulletin", url: "https://academicbulletins.sc.edu/alpha/",
    retrieved_at: UPDATED, sha256: "0".repeat(64),
  }],
  ...change,
});

export const auditResult = (change: Partial<AuditResult> = {}): AuditResult => ({
  year: YEAR, programs: [programAudit()], unused: [], warnings: [], data_updated_at: UPDATED,
  disclaimer: "This is an unofficial audit. Confirm requirements with your advisor.", ...change,
});

export const graphNode = (code: string, change: Partial<GraphNode> = {}): GraphNode => ({
  code, title: `Title of ${code}`, hours: { min: 3, max: 3 }, status: "available",
  required: true, depth: 0, unparsed: [], aliases: [], program_ids: ["alpha"], groups: [],
  notes: [], ...change,
});

export const planned = (label: string, change: Partial<PlannedItem> = {}): PlannedItem => ({
  label, course: change.requirement ? null : label, outcome: null, requirement: null, hours: 3,
  satisfies: [], options: [], min_grade: null, offering: "unknown", prerequisites: "confirmed",
  locked: false, problems: [], ...change,
});

export const plannedTerm = (
  term: string, items: PlannedItem[], problems: string[] = [],
): PlannedTerm => ({
  term, items, problems, hours: items.reduce((sum, item) => sum + item.hours, 0),
});

export const planResult = (change: Partial<PlanResult> = {}): PlanResult => ({
  outcome: "complete", terms: [], blockers: [], open_items: [], unmet: [], warnings: [],
  checks_meeting_times: false, data_updated_at: UPDATED,
  disclaimer: "This is an unofficial plan. Meeting times and seats are not checked.", ...change,
});

export const meta: Meta = {
  catalog_years: [YEAR],
  years: [{
    year: YEAR, updated_at: UPDATED, course_count: 10,
    programs: { verified: 0, ingested: 2, not_yet: 1 },
  }],
};

const course = (code: string): CourseDetail => ({
  code, title: `Title of ${code}`, hours: { min: 3, max: 3 }, prerequisites: null,
  corequisites: null, cross_listed: [], mutually_exclusive_with: [], companion: null,
  repeatable: false, max_degree_hours: null, core: [], seasons: [], unparsed: [],
  url: "https://academicbulletins.sc.edu/course/", updated_at: UPDATED,
});

type Reply = object | ((init: RequestInit) => object | Promise<object>);

export interface Routes {
  meta?: Meta;
  parse?: Reply;
  programs?: ProgramSummary[];
  audit?: Reply;
  graph?: Reply;
  plan?: Reply;
  check?: Reply;
  course?: Reply;
}

export function failure(status: number, code: string, message = "Stated by the API."): Response {
  return Response.json({ detail: { code, message } }, { status });
}

/** Answers the API's routes with typed data and records what was sent. */
export function mockApi(routes: Routes = {}) {
  const replies: [RegExp, Reply][] = [
    [/^\/api\/v1\/meta$/, routes.meta ?? meta],
    [/^\/api\/v1\/programs\?/, {
      year: YEAR, programs: routes.programs ?? [program("alpha", { title: "Alpha, B.S." })],
    } satisfies ProgramList],
    [/^\/api\/v1\/transcripts\/parse$/, routes.parse ?? transcript()],
    [/^\/api\/v1\/audit$/, routes.audit ?? auditResult()],
    [/^\/api\/v1\/graph$/, routes.graph ??
      ({ nodes: [graphNode("CSCE 145")], edges: [], lists: [] } satisfies PrereqGraph)],
    [/^\/api\/v1\/plan$/, routes.plan ?? planResult()],
    [/^\/api\/v1\/plan\/check$/, routes.check ?? planResult()],
    [/^\/api\/v1\/courses\//, routes.course ?? course("CSCE 146")],
  ];
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init = {}) => {
    const found = replies.find(([path]) => path.test(String(input)));
    if (!found) throw new Error(`No mock for ${String(input)}`);
    const reply = typeof found[1] === "function" ? await found[1](init) : found[1];
    return reply instanceof Response ? reply.clone() : Response.json(reply);
  });
}

export function openApp(routes?: Routes) {
  const api = mockApi(routes);
  const user = userEvent.setup({ applyAccept: false });
  render(<PlannerApp />);
  return { api, user };
}

export function savedFile(change: object = {}): File {
  return new File([JSON.stringify({
    format: "gamecock-planner", version: 1, year: YEAR, program_ids: ["alpha"],
    records: [record()], attested: [], choices: [], reviewed: [], ...change,
  })], "saved.json", { type: "application/json" });
}
