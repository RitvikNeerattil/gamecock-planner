"use client";

import { createContext, useContext, type Dispatch, type ReactNode } from "react";

import type { ApiError } from "./api/client";
import type { Meta, ProgramSummary } from "./api/types";
import type { Session, SessionAction } from "./session/state";

/** In order. M6 adds `planner` here, a label in STEP_LABELS, and its case in planner-app.tsx. */
export const STEPS = ["upload", "review", "programs", "audit", "graph"] as const;
export type Step = (typeof STEPS)[number];

export const STEP_LABELS: Record<Step, string> = {
  upload: "Upload",
  review: "Review",
  programs: "Programs",
  audit: "Audit",
  graph: "Graph",
};

/** What the header and several steps need to know about the catalog. */
export interface CatalogState {
  meta: Meta | undefined;
  /** The chosen year, or the newest one until the student chooses. */
  year: string | null;
  programs: ProgramSummary[] | undefined;
  error: ApiError | undefined;
  retry: () => void;
}

export interface Planner {
  session: Session;
  catalog: CatalogState;
  dispatch: Dispatch<SessionAction>;
  go: (step: Step) => void;
  /** Spoken by screen readers. With `visible`, also shown at the top of the step. */
  announce: (text: string, visible?: boolean) => void;
  showCourse: (code: string) => void;
  confirm: (question: {
    title: string; body: ReactNode; action: string; cancel: string;
  }) => Promise<boolean>;
}

export const PlannerContext = createContext<Planner | null>(null);

export function usePlanner(): Planner {
  const planner = useContext(PlannerContext);
  if (!planner) throw new Error("usePlanner needs a PlannerContext");
  return planner;
}
