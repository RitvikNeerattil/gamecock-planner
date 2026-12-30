/**
 * Everything the student gave us. It lives in React state and nowhere else: not in storage,
 * cookies, the URL or logs. The only way out is a file the student saves (file.ts).
 */
import type {
  CourseRecord, ParsedTranscript, ParseIssue, PlanPreferences, PlanResult, TranscriptTotals,
} from "../api/types";
import { reviewKey } from "../domain/issues";
import type { PlanItem } from "../domain/plan";

export interface Session {
  records: CourseRecord[];
  printed: TranscriptTotals | null;
  issues: ParseIssue[];
  /** Row notices the student has dealt with, as `record-id/issue-code`. */
  reviewed: string[];
  year: string | null;
  programIds: string[];
  /** Both as `program-id/node-id`, the form the audit takes. */
  attested: string[];
  choices: string[];
  /** Null until the student changes one. The planner then suggests them. */
  preferences: PlanPreferences | null;
  plan: PlanItem[] | null;
  /** The API's last answer about the plan, and the request it answers. Never saved. */
  checked: { key: string; result: PlanResult } | null;
  /** Counts changes, so we know whether the last saved file is out of date. */
  revision: number;
  savedRevision: number;
}

export type SavedSession = Pick<
  Session,
  "records" | "reviewed" | "year" | "programIds" | "attested" | "choices" | "preferences" | "plan"
>;

export type SessionAction =
  | { type: "transcript-read"; transcript: ParsedTranscript }
  | { type: "record-saved"; record: CourseRecord }
  | { type: "record-removed"; id: string }
  | { type: "record-restored"; record: CourseRecord; index: number }
  | { type: "issue-reviewed"; recordId: string; code: string }
  | { type: "general-issues-dismissed" }
  | { type: "year-chosen"; year: string }
  | { type: "program-toggled"; id: string; year: string }
  | { type: "attested"; key: string; value: boolean }
  | { type: "choice-made"; siblings: string[]; key: string | null }
  | { type: "answers-cleared" }
  | { type: "preferences-set"; preferences: PlanPreferences }
  | {
    type: "plan-built"; preferences: PlanPreferences; plan: PlanItem[]; key: string;
    result: PlanResult;
  }
  | { type: "plan-edited"; plan: PlanItem[] | null }
  | { type: "plan-checked"; key: string; result: PlanResult }
  | { type: "file-opened"; saved: SavedSession }
  | { type: "file-saved" }
  | { type: "reset" };

export const MAX_RECORDS = 200;
export const MAX_PROGRAMS = 6;

export const emptySession: Session = {
  records: [], printed: null, issues: [], reviewed: [], year: null, programIds: [],
  attested: [], choices: [], preferences: null, plan: null, checked: null, revision: 0, savedRevision: 0,
};

function toggled(list: readonly string[], item: string): string[] {
  return list.includes(item) ? list.filter((entry) => entry !== item) : [...list, item];
}

function change(session: Session, action: SessionAction): Session {
  switch (action.type) {
    case "transcript-read":
      return {
        ...session,
        records: action.transcript.records,
        printed: action.transcript.printed,
        issues: action.transcript.issues,
        reviewed: [],
      };
    case "record-saved": {
      const { record } = action;
      const known = session.records.some((row) => row.id === record.id);
      return {
        ...session,
        records: known
          ? session.records.map((row) => (row.id === record.id ? record : row))
          : [...session.records, record],
      };
    }
    case "record-removed":
      return { ...session, records: session.records.filter((row) => row.id !== action.id) };
    case "record-restored":
      return { ...session, records: session.records.toSpliced(action.index, 0, action.record) };
    case "issue-reviewed":
      return {
        ...session,
        reviewed: [...session.reviewed, reviewKey(action.recordId, action.code)],
      };
    case "general-issues-dismissed":
      return { ...session, issues: session.issues.filter((issue) => issue.record_id) };
    case "year-chosen":
      if (action.year === session.year) return session;
      // Programs, confirmations and choices name things in one year's catalog.
      return {
        ...session, year: action.year, programIds: [], attested: [], choices: [], plan: null,
        checked: null,
      };
    case "program-toggled": {
      const programIds = toggled(session.programIds, action.id);
      const kept = (key: string) => programIds.includes(key.split("/", 1)[0]!);
      return {
        ...session,
        year: action.year,
        programIds,
        attested: session.attested.filter(kept),
        choices: session.choices.filter(kept),
        // An open choice belongs to a requirement of its program. Planned courses can stay.
        plan: session.plan?.filter((item) => !item.requirement || kept(item.requirement)) ?? null,
      };
    }
    case "attested": {
      const others = session.attested.filter((key) => key !== action.key);
      return { ...session, attested: action.value ? [...others, action.key] : others };
    }
    case "choice-made": {
      const others = session.choices.filter((key) => !action.siblings.includes(key));
      return { ...session, choices: action.key ? [...others, action.key] : others };
    }
    case "answers-cleared":
      return { ...session, attested: [], choices: [] };
    case "preferences-set":
      return { ...session, preferences: action.preferences };
    case "plan-built":
      return {
        ...session,
        preferences: action.preferences,
        plan: action.plan,
        checked: { key: action.key, result: action.result },
      };
    case "plan-edited":
      return { ...session, plan: action.plan };
    case "file-opened":
      return { ...emptySession, ...action.saved };
    case "file-saved":
    case "plan-checked":
    case "reset":
      return session;
  }
}

export function sessionReducer(session: Session, action: SessionAction): Session {
  if (action.type === "reset") return emptySession;
  if (action.type === "file-saved") return { ...session, savedRevision: session.revision };
  if (action.type === "plan-checked") {
    return { ...session, checked: { key: action.key, result: action.result } };
  }
  const next = change(session, action);
  if (next === session) return session;
  const revision = session.revision + 1;
  return {
    ...next,
    revision,
    savedRevision: action.type === "file-opened" ? revision : session.savedRevision,
  };
}

export function hasWork(session: Session): boolean {
  return session.records.length > 0 || session.programIds.length > 0;
}

export function hasUnsavedWork(session: Session): boolean {
  return hasWork(session) && session.revision !== session.savedRevision;
}

/** An id no current record uses. Parsed rows are `r1`, `r2`; rows added by hand are `m1`, `m2`. */
export function newRecordId(records: readonly CourseRecord[]): string {
  const used = new Set(records.map((row) => row.id));
  let n = records.length + 1;
  while (used.has(`m${n}`)) n += 1;
  return `m${n}`;
}
