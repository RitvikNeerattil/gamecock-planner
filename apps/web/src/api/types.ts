import type { components } from "./schema";

type Schemas = components["schemas"];

export type AppliedCourse = Schemas["AppliedCourse"];
export type AuditNode = Schemas["AuditNode"];
export type AuditRequest = Schemas["AuditRequest"];
export type AuditResult = Schemas["AuditResult"];
export type CourseRecord = Schemas["CourseRecord"];
export type CourseDetail = Schemas["CourseDetail"];
export type GraphEdge = Schemas["GraphEdge"];
export type GraphGroup = Schemas["GraphGroup"];
export type GraphList = Schemas["GraphList"];
export type GraphNode = Schemas["GraphNode"];
export type GraphRequest = Schemas["GraphRequest"];
export type Meta = Schemas["Meta"];
export type ParseIssue = Schemas["ParseIssue"];
export type ParsedTranscript = Schemas["ParsedTranscript"];
export type Placement = Schemas["Placement"];
export type PlanCheckRequest = Schemas["PlanCheckRequest"];
export type PlannedItem = Schemas["PlannedItem"];
export type PlannedTerm = Schemas["PlannedTerm"];
export type PlanPreferences = Schemas["PlanPreferences"];
export type PlanRequest = Schemas["PlanRequest"];
export type PlanResult = Schemas["PlanResult"];
export type PrereqExpr = Schemas["PrereqExpr"];
export type PrereqGraph = Schemas["PrereqGraph"];
export type ProgramAudit = Schemas["ProgramAudit"];
export type ProgramList = Schemas["ProgramList"];
export type ProgramSummary = Schemas["ProgramSummary"];
export type TranscriptTotals = Schemas["TranscriptTotals"];

export type AuditStatus = AuditNode["status"];
export type Origin = CourseRecord["origin"];
export type RecordStatus = CourseRecord["status"];
