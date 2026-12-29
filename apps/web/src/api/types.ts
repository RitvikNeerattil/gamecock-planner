import type { components } from "./schema";

type Schemas = components["schemas"];

export type AppliedCourse = Schemas["AppliedCourse"];
export type AuditNode = Schemas["AuditNode"];
export type AuditRequest = Schemas["AuditRequest"];
export type AuditResult = Schemas["AuditResult"];
export type CourseRecord = Schemas["CourseRecord"];
export type ParseIssue = Schemas["ParseIssue"];
export type ParsedTranscript = Schemas["ParsedTranscript"];
export type ProgramAudit = Schemas["ProgramAudit"];
export type TranscriptTotals = Schemas["TranscriptTotals"];

export type AuditStatus = AuditNode["status"];
export type Origin = CourseRecord["origin"];
export type RecordStatus = CourseRecord["status"];
