"use client";

import { createContext, useContext, type Dispatch, type ReactNode } from "react";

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

export interface Planner {
  session: Session;
  dispatch: Dispatch<SessionAction>;
  go: (step: Step) => void;
  /** Spoken by screen readers. With `visible`, also shown at the top of the step. */
  announce: (text: string, visible?: boolean) => void;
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
