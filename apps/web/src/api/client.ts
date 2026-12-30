import type {
  AuditRequest, AuditResult, CourseDetail, GraphRequest, Meta, ParsedTranscript,
  PlanCheckRequest, PlanRequest, PlanResult, PrereqGraph, ProgramList,
} from "./types";

/** A failed request. `code` is the API's stable error code, or `network` if nothing answered. */
export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function detailOf(body: unknown): { code: string; message: string } | null {
  if (typeof body !== "object" || body === null || !("detail" in body)) return null;
  const { detail } = body;
  if (typeof detail !== "object" || detail === null) return null;
  const { code, message } = detail as Record<string, unknown>;
  return typeof code === "string" && typeof message === "string" ? { code, message } : null;
}

export async function send<T>(path: string, init: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, { credentials: "omit", ...init });
  } catch (error) {
    if (init.signal?.aborted) throw error;
    throw new ApiError("network", "We could not reach the server. Check your connection.");
  }
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok || body === null) {
    const detail = detailOf(body);
    throw new ApiError(
      detail?.code ?? `http-${response.status}`,
      detail?.message ?? "The server gave an answer we could not read.",
    );
  }
  return body as T;
}

export function postJson<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  return send<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    cache: "no-store",
    signal,
  });
}

export function parseTranscript(file: File, signal?: AbortSignal): Promise<ParsedTranscript> {
  const form = new FormData();
  // A fixed name: the student's own file name can hold their name, and nobody needs it.
  form.append("file", new File([file], "transcript.pdf", { type: "application/pdf" }));
  return send("/api/v1/transcripts/parse", {
    method: "POST",
    body: form,
    cache: "no-store",
    signal,
  });
}

export function auditDegree(request: AuditRequest, signal?: AbortSignal): Promise<AuditResult> {
  return postJson("/api/v1/audit", request, signal);
}

export function buildGraph(request: GraphRequest, signal?: AbortSignal): Promise<PrereqGraph> {
  return postJson("/api/v1/graph", request, signal);
}

export function buildPlan(request: PlanRequest, signal?: AbortSignal): Promise<PlanResult> {
  return postJson("/api/v1/plan", request, signal);
}

export function checkPlan(request: PlanCheckRequest, signal?: AbortSignal): Promise<PlanResult> {
  return postJson("/api/v1/plan/check", request, signal);
}

export function getMeta(signal?: AbortSignal): Promise<Meta> {
  return send("/api/v1/meta", { signal });
}

export function listPrograms(year: string, signal?: AbortSignal): Promise<ProgramList> {
  return send(`/api/v1/programs?${new URLSearchParams({ year })}`, { signal });
}

/** Not cached: which courses a student looks up says something about their record. */
export function getCourse(
  code: string, year: string, signal?: AbortSignal,
): Promise<CourseDetail> {
  return send(
    `/api/v1/courses/${encodeURIComponent(code)}?${new URLSearchParams({ year })}`,
    { cache: "no-store", signal },
  );
}
