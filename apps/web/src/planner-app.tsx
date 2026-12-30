"use client";

import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";

import { useCatalog } from "./api/use-catalog";
import {
  PlannerContext, STEP_LABELS, STEPS, usePlanner, type Planner, type Step,
} from "./planner-context";
import { useSavedFile } from "./session/saved-file";
import { emptySession, hasUnsavedWork, hasWork, sessionReducer } from "./session/state";
import { AuditStep } from "./steps/audit";
import { GraphStep } from "./steps/graph";
import { PlanStep } from "./steps/plan";
import { ProgramsStep } from "./steps/programs";
import { ReviewStep } from "./steps/review";
import { UploadStep } from "./steps/upload";
import { useConfirm } from "./ui/confirm";
import { CourseDialog } from "./ui/course-details";
import { FileButton, Notice } from "./ui/parts";

const APP_NAME = "Gamecock Planner";

function isStep(value: unknown): value is Step {
  return STEPS.some((step) => step === value);
}

/** The step is kept in the history entry, not the address, so Back works and links hold nothing. */
function useStep(): [Step, (step: Step) => void] {
  const [step, setStep] = useState<Step>("upload");
  const moved = useRef(false);

  useEffect(() => {
    const back = (event: PopStateEvent) => {
      const previous: unknown = event.state?.step;
      moved.current = true;
      setStep(isStep(previous) ? previous : "upload");
    };
    window.addEventListener("popstate", back);
    return () => window.removeEventListener("popstate", back);
  }, []);

  useEffect(() => {
    if (!moved.current) return;
    document.title = `${STEP_LABELS[step]} — ${APP_NAME}`;
    window.scrollTo(0, 0);
    document.getElementById("step-title")?.focus({ preventScroll: true });
  }, [step]);

  const go = useCallback((next: Step) => {
    moved.current = true;
    if (window.history.state?.step !== next) window.history.pushState({ step: next }, "");
    setStep(next);
  }, []);
  return [step, go];
}

function StepContent({ step }: { step: Step }) {
  switch (step) {
    case "upload": return <UploadStep />;
    case "review": return <ReviewStep />;
    case "programs": return <ProgramsStep />;
    case "audit": return <AuditStep />;
    case "graph": return <GraphStep />;
    case "plan": return <PlanStep />;
  }
}

function SessionSummary() {
  const { session, catalog, go } = usePlanner();
  const count = session.records.length;
  const names = session.programIds.map(
    (id) => catalog.programs?.find((program) => program.id === id)?.title ?? id,
  );
  return (
    <p>
      {session.year && names.length > 0 && <strong>{names.join(" + ")}, {session.year}. </strong>}
      {count} {count === 1 ? "course" : "courses"} in your list.{" "}
      <button type="button" className="link" onClick={() => go("programs")}>
        {names.length ? "Change year or programs" : "Choose programs"}
      </button>
    </p>
  );
}

function SessionBar() {
  const { session, dispatch, go, announce, confirm } = usePlanner();
  const { save, open } = useSavedFile();
  const [error, setError] = useState<string | null>(null);
  if (!hasWork(session)) return null;

  const reset = async () => {
    const sure = await confirm({
      title: "Start over?",
      body: "This clears your courses, programs, confirmations and plan from this tab. You cannot undo it.",
      action: "Clear everything",
      cancel: "Keep my work",
    });
    if (!sure) return;
    dispatch({ type: "reset" });
    go("upload");
    announce("Your work was cleared from this tab.", true);
  };

  return (
    <div className="session-bar">
      <SessionSummary />
      <div className="session-tools">
      <button type="button" className="button quiet" onClick={save}>Save to a file</button>
      <FileButton accept="application/json,.json" className="button quiet"
        onFile={async (file) => setError(await open(file))}>
        Open a saved file
      </FileButton>
      <button type="button" className="button quiet" onClick={reset}>Start over</button>
      {error && <Notice tone="error" icon="warning" alert>{error}</Notice>}
      </div>
    </div>
  );
}

export function PlannerApp() {
  const [session, dispatch] = useReducer(sessionReducer, emptySession);
  const [step, go] = useStep();
  const [status, setStatus] = useState({ text: "", visible: false });
  const [dialog, confirm] = useConfirm();
  const [course, showCourse] = useState<string | null>(null);
  const catalog = useCatalog(session.year);
  const unsaved = hasUnsavedWork(session);

  const announce = useCallback(
    (text: string, visible = false) => setStatus({ text, visible }), [],
  );

  useEffect(() => {
    if (!unsaved) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [unsaved]);

  const planner = useMemo<Planner>(() => ({
    session,
    catalog,
    dispatch,
    showCourse,
    go: (next) => {
      setStatus({ text: "", visible: false });
      go(next);
    },
    announce,
    confirm,
  }), [session, catalog, go, announce, confirm]);

  return (
    <PlannerContext value={planner}>
      <a className="skip-link" href="#main-content">Skip to main content</a>
      <header className="site-header">
        <div className="masthead">
          <p className="wordmark">{APP_NAME}</p>
          <p className="unofficial">
            Unofficial student tool. Not affiliated with the University of South Carolina.
          </p>
        </div>
        <nav aria-label="Steps">
          <ol className="steps">
            {STEPS.map((name) => (
              <li key={name}>
                <button type="button" aria-current={name === step ? "step" : undefined}
                  onClick={() => planner.go(name)}>
                  {STEP_LABELS[name]}
                </button>
              </li>
            ))}
          </ol>
        </nav>
      </header>
      <main id="main-content" tabIndex={-1}>
        <SessionBar />
        <p role="status" className={status.visible ? "status-line" : "sr-only"}>{status.text}</p>
        <StepContent step={step} />
      </main>
      <footer className="site-footer">
        <p>
          Your courses, choices, confirmations and plan stay in this browser tab’s memory.
          Reloading or closing the tab erases them.
        </p>
        <p>
          {APP_NAME} is unofficial. Always verify your plans with your academic advisor.
        </p>
      </footer>
      {dialog}
      {course && <CourseDialog key={course} code={course} onClose={() => showCourse(null)} />}
    </PlannerContext>
  );
}
