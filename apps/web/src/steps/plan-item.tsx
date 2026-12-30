"use client";

import { useEffect, useId, useRef, useState, type FormEvent } from "react";

import { hoursText, isCatalogCode, normalizeCode } from "../domain/courses";
import { OFFERING, PREREQUISITES, type ItemDetail, type PlanItem } from "../domain/plan";
import { CourseCode } from "../ui/course-details";
import { Icon } from "../ui/icons";
import { Badge } from "../ui/parts";

/** Set while dragging. A type of our own, so other pages and files are not accepted. */
export const DRAG_TYPE = "application/x-planned-item";

export interface ItemActions {
  move: (item: PlanItem, term: string) => void;
  lock: (item: PlanItem) => void;
  replace: (item: PlanItem, course: string) => void;
  remove: (item: PlanItem) => void;
}

const CODE_ERROR = "Enter a subject and number, such as CSCE 145.";

/** Null when the text is not a course the catalog could hold. */
export function readCode(raw: string): string | null {
  const code = normalizeCode(raw);
  return code && isCatalogCode(code) ? code : null;
}

export function CodeField({ label, value, error, onChange }: {
  label: string; value: string; error: boolean; onChange: (value: string) => void;
}) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} type="text" className="code" value={value} maxLength={20} autoComplete="off"
        autoCapitalize="characters" spellCheck={false} aria-invalid={error || undefined}
        aria-describedby={error ? `${id}-error` : undefined}
        onChange={(event) => onChange(event.target.value)} />
      {error && <p id={`${id}-error`} className="field-error">{CODE_ERROR}</p>}
    </div>
  );
}

function Editor({ item, detail, terms, actions, onDone, onClose }: {
  item: PlanItem; detail: ItemDetail | undefined; terms: readonly string[]; actions: ItemActions;
  onDone: () => void; onClose: () => void;
}) {
  const others = terms.filter((term) => term !== item.term);
  const [term, setTerm] = useState(() => terms[terms.indexOf(item.term) + 1] ?? others[0] ?? "");
  const [code, setCode] = useState("");
  const [error, setError] = useState(false);
  const id = useId();
  const select = useRef<HTMLSelectElement>(null);
  const options = (detail?.item.options ?? []).slice(0, 12);
  const open = item.course === null;

  useEffect(() => {
    select.current?.focus();
  }, []);

  const replace = (event: FormEvent) => {
    event.preventDefault();
    const course = readCode(code);
    setError(!course);
    if (course) {
      onDone();
      actions.replace(item, course);
    } else (event.currentTarget as HTMLFormElement).querySelector("input")?.focus();
  };

  return (
    <div className="plan-editor">
      <form className="inline-form" onSubmit={(event) => {
        event.preventDefault();
        if (!term) return;
        onDone();
        actions.move(item, term);
      }}>
        <label htmlFor={id}>Move to</label>
        <select ref={select} id={id} value={term} onChange={(event) => setTerm(event.target.value)}>
          {others.map((other) => <option key={other}>{other}</option>)}
        </select>
        <button type="submit" className="button">Move</button>
      </form>
      <form onSubmit={replace} noValidate>
        <CodeField label={open ? "Course you choose" : "Take another course instead"} value={code}
          error={error} onChange={setCode} />
        {options.length > 0 && (
          <div className="suggestions" role="group"
            aria-label={open ? "Some courses that fit" : "Courses that fill the same place"}>
            {options.map((option) => (
              <button key={option} type="button" className="link code"
                onClick={() => setCode(option)}>
                {option}
              </button>
            ))}
          </div>
        )}
        <button type="submit" className="button">Use this course</button>
      </form>
      <div className="actions">
        <button type="button" className="button quiet danger" onClick={() => actions.remove(item)}>
          Remove from plan
        </button>
        <button type="button" className="button quiet" onClick={onClose}>Close</button>
      </div>
    </div>
  );
}

/** Problems and doubts get a badge. What is fine is said once, quietly. */
function Facts({ item, detail }: { item: PlanItem; detail: ItemDetail | undefined }) {
  if (!detail) return null;
  const { min_grade, prerequisites, offering, options } = detail.item;
  const grade = min_grade ? `${min_grade} or better needed` : null;
  if (item.course === null) {
    return (
      <p className="plan-facts">
        {[grade, options.length > 0 && `For example ${options.slice(0, 3).join(", ")}`]
          .filter(Boolean).join(" · ")}
      </p>
    );
  }
  const fine = prerequisites === "confirmed" || prerequisites === "conditional";
  const quiet = [
    grade,
    detail.current && fine && PREREQUISITES[prerequisites],
    detail.current && offering !== "conflict" && OFFERING[offering],
  ].filter(Boolean);
  return (
    <>
      {quiet.length > 0 && <p className="plan-facts">{quiet.join(" · ")}</p>}
      {detail.current && (!fine || offering === "conflict") && (
        <div className="badges">
          {!fine && (
            <Badge tone={prerequisites === "unmet" ? "error" : "review"}
              icon={prerequisites === "unmet" ? "warning" : "advisor"}>
              {PREREQUISITES[prerequisites]}
            </Badge>
          )}
          {offering === "conflict" && (
            <Badge tone="error" icon="warning">{OFFERING.conflict}</Badge>
          )}
        </div>
      )}
    </>
  );
}

export function PlanCard({ item, detail, terms, actions, termLocked }: {
  item: PlanItem; detail: ItemDetail | undefined; terms: readonly string[]; actions: ItemActions;
  termLocked: boolean;
}) {
  const [editing, setEditing] = useState(false);
  const hours = detail?.item.hours ?? item.hours;
  const problems = detail?.current ? detail.item.problems : [];
  const name = <span className="sr-only">{item.label}, {item.term}</span>;
  const change = `change-${item.id}`;
  return (
    <li className={`plan-item${item.course ? "" : " plan-choice"}${problems.length ? " plan-problem" : ""}`}
      draggable={!editing}
      onDragStart={(event) => {
        event.dataTransfer.setData(DRAG_TYPE, item.id);
        event.dataTransfer.effectAllowed = "move";
      }}>
      <div className="plan-line">
        <p className="plan-name">
          {item.course ? <CourseCode code={item.course} /> : <strong>{item.label}</strong>}
          {hours !== null && <span className="muted"> {hoursText(hours)}</span>}
          {!item.course && <Badge tone="progress" icon="choice">Your choice</Badge>}
        </p>
        <div className="plan-controls">
          {!termLocked && (
            <button type="button" className="button quiet" aria-pressed={item.locked}
              onClick={() => actions.lock(item)}>
              <Icon name="lock" />Lock {name}
            </button>
          )}
          <button type="button" id={change} className="button quiet" aria-expanded={editing}
            onClick={() => setEditing(!editing)}>
            Change {name}
          </button>
        </div>
      </div>
      <Facts item={item} detail={detail} />
      {item.locked && !termLocked && <p className="print-only">Locked in this term</p>}
      {problems.length > 0 && (
        <ul className="plan-problems">
          {problems.map((problem) => (
            <li key={problem}><Icon name="warning" /><span>{problem}</span></li>
          ))}
        </ul>
      )}
      {editing && (
        <Editor item={item} detail={detail} terms={terms} actions={actions}
          onDone={() => setEditing(false)}
          onClose={() => {
            setEditing(false);
            document.getElementById(change)?.focus();
          }} />
      )}
    </li>
  );
}
