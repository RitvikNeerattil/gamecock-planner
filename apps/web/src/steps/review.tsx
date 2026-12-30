"use client";

import { Fragment, useEffect, useId, useMemo, useRef, useState } from "react";

import type { CourseRecord, TranscriptTotals } from "../api/types";
import { describeRecord, formatHours, hoursText } from "../domain/courses";
import { classify, gradeChoices } from "../domain/grades";
import { generalIssues, rowIssues, type RowIssue } from "../domain/issues";
import { computeTotals, totalMatches, totalsMatch, type TotalKey } from "../domain/totals";
import { usePlanner } from "../planner-context";
import { MAX_RECORDS, newRecordId } from "../session/state";
import { Badge, Notice } from "../ui/parts";
import { CourseForm } from "./course-form";

const TOTALS: [TotalKey, string][] = [
  ["attempted", "Hours attempted"],
  ["earned", "Hours earned"],
  ["gpa_hours", "Hours in your GPA"],
  ["quality_points", "Quality points"],
  ["gpa", "GPA"],
];

function groupOf(row: CourseRecord): string {
  if (row.status === "in_progress") return "In progress";
  if (row.origin !== "usc") return "Transfer and exam credit";
  return row.status === "completed" ? "Completed" : "No credit earned";
}

const GROUPS = ["Completed", "In progress", "Transfer and exam credit", "No credit earned"];

function formatTotal(key: TotalKey, value: number | null | undefined): string {
  if (value == null) return "None yet";
  return key === "gpa" ? value.toFixed(2) : formatHours(value);
}

function Totals({ printed, records }: {
  printed: TranscriptTotals | null; records: readonly CourseRecord[];
}) {
  const computed = useMemo(() => computeTotals(records), [records]);
  const compare = printed !== null && totalsMatch(computed, printed) !== null;
  const matches = compare ? totalsMatch(computed, printed) : null;
  return (
    <section aria-labelledby="totals-title">
      <h2 id="totals-title">Totals</h2>
      <table className="totals">
        <caption className="sr-only">
          {compare ? "Totals from your list and from your transcript" : "Totals from your list"}
        </caption>
        <thead>
          <tr>
            <th scope="col">Total</th>
            <th scope="col" className="number">From this list</th>
            {compare && <th scope="col" className="number">On your transcript</th>}
          </tr>
        </thead>
        <tbody>
          {TOTALS.map(([key, label]) => {
            const same = compare ? totalMatches(key, computed, printed) : null;
            return (
              <tr key={key}>
                <th scope="row">{label}</th>
                <td className="number">{formatTotal(key, computed[key])}</td>
                {compare && (
                  <td className="number">
                    {printed[key] == null ? "Not printed" : formatTotal(key, printed[key])}
                    {same === false && <Badge tone="review" icon="warning">Differs</Badge>}
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
      {matches === false && (
        <Notice tone="review" icon="warning" title="These totals do not match your transcript">
          <p>
            A course may be missing or misread. Compare the list below with your transcript, above
            all hours, grades and repeats. You can go on without a match.
          </p>
        </Notice>
      )}
      {matches && <p className="muted">Our totals match the ones printed on your transcript.</p>}
      {printed && !compare && (
        <p className="muted">Your transcript printed no totals, so we could not compare them.</p>
      )}
    </section>
  );
}

function ConfirmGrade({ row, onConfirm }: {
  row: CourseRecord; onConfirm: (record: CourseRecord) => void;
}) {
  const [grade, setGrade] = useState("");
  const id = useId();
  return (
    <div className="inline-form">
      <label htmlFor={id}>What does {row.grade ?? "this grade"} stand for?</label>
      <select id={id} value={grade} onChange={(event) => setGrade(event.target.value)}>
        <option value="">I do not know yet</option>
        {gradeChoices(row.origin).map((choice) => (
          <option key={choice.value} value={choice.value}>{choice.label}</option>
        ))}
      </select>
      {grade && (
        <button type="button" className="button"
          onClick={() => onConfirm({ ...row, grade, status: classify(grade, row.origin) })}>
          Confirm {grade}
        </button>
      )}
    </div>
  );
}

function RowNotice({ row, issue, onEdit, onDone }: {
  row: CourseRecord; issue: RowIssue; onEdit: () => void; onDone: (message: string) => void;
}) {
  const { dispatch } = usePlanner();
  const update = (record: CourseRecord, message: string) => {
    dispatch({ type: "record-saved", record });
    onDone(message);
  };
  const dismiss = (message: string) => {
    dispatch({ type: "issue-reviewed", recordId: row.id, code: issue.code });
    onDone(message);
  };
  return (
    <div className="row-notice">
      <Badge tone={issue.warning ? "review" : "plain"} icon={issue.warning ? "warning" : "info"}>
        {issue.warning ? "Needs your answer" : "Please check"}
      </Badge>
      <p>{issue.message}</p>
      {issue.code === "unknown-grade" && (
        <ConfirmGrade row={row}
          onConfirm={(record) => update(record, `Confirmed ${record.grade} for ${row.code}.`)} />
      )}
      {issue.later && (
        <div className="actions">
          <button type="button" className="button"
            onClick={() => update(
              { ...row, superseded: true },
              `${describeRecord(row)} no longer earns credit. The later attempt does.`,
            )}>
            Count only the later one
          </button>
          <button type="button" className="button"
            onClick={() => dismiss(`Kept both attempts at ${row.code}.`)}>
            Both can count
          </button>
        </div>
      )}
      {!issue.later && issue.code !== "unknown-grade" && (
        <div className="actions">
          <button type="button" className="button" onClick={onEdit}>
            {issue.code === "missing-term" ? "Add the term" : "Edit this course"}
          </button>
          <button type="button" className="button quiet"
            onClick={() => dismiss(`Left ${row.code} as it is.`)}>
            Leave as it is
          </button>
        </div>
      )}
    </div>
  );
}

function marks(row: CourseRecord): string[] {
  return [
    ...(row.superseded ? ["Repeated later, earns no credit"] : []),
    ...(row.excluded_from_gpa ? ["Forgiven, not in your GPA"] : []),
    ...(row.origin === "exam" ? ["Exam credit"] : []),
  ];
}

export function ReviewStep() {
  const { session, dispatch, go, announce } = usePlanner();
  const { records } = session;
  const [editing, setEditing] = useState<string | null>(null);
  const [removed, setRemoved] = useState<{ record: CourseRecord; index: number } | null>(null);
  /** Where focus goes once the next render has put the element on the page. */
  const focusNext = useRef<string>(undefined);

  useEffect(() => {
    if (!focusNext.current) return;
    const target = document.getElementById(focusNext.current);
    if (target) {
      focusNext.current = undefined;
      target.focus();
    }
  });

  const issues = useMemo(
    () => rowIssues(records, session.issues, session.reviewed),
    [records, session.issues, session.reviewed],
  );
  const general = generalIssues(session.issues);
  const adding = editing === "new";
  const full = records.length >= MAX_RECORDS;

  const close = (id: string) => {
    focusNext.current = id === "new" ? "add-course" : `edit-${id}`;
    setEditing(null);
  };
  const save = (record: CourseRecord) => {
    const isNew = !records.some((row) => row.id === record.id);
    dispatch({ type: "record-saved", record });
    setRemoved(null);
    close(isNew ? "new" : record.id);
    announce(isNew ? `Added ${record.code}.` : `Saved ${record.code}.`);
  };
  const remove = (record: CourseRecord) => {
    setRemoved({ record, index: records.indexOf(record) });
    dispatch({ type: "record-removed", id: record.id });
    setEditing(null);
    focusNext.current = "undo-remove";
    announce(`Removed ${describeRecord(record)}.`);
  };

  const next = GROUPS
    .map((name) => ({ name, rows: records.filter((row) => groupOf(row) === name) }))
    .filter((group) => group.rows.length);

  return (
    <>
      <h1 id="step-title" tabIndex={-1}>Check your courses</h1>
      <p className="lede">
        {records.length
          ? "Fix anything we misread. The audit uses this list, not your transcript."
          : "Add the courses you have finished, transferred or are taking now."}
      </p>

      {general.length > 0 && (
        <Notice tone="review" icon="warning"
          title={general.length === 1
            ? "We could not read one line of your transcript"
            : `We could not read ${general.length} lines of your transcript`}>
          <ul>
            {general.map((issue, index) => <li key={index}>{issue.message}</li>)}
          </ul>
          <p>Compare the list with your transcript and add what is missing.</p>
          <button type="button" className="button"
            onClick={() => {
              dispatch({ type: "general-issues-dismissed" });
              focusNext.current = "step-title";
            }}>
            I have checked this
          </button>
        </Notice>
      )}

      {issues.size > 0 && (
        <Notice tone="plain" icon="info"
          title={issues.size === 1 ? "1 course to check" : `${issues.size} courses to check`}>
          <ul className="jump-list">
            {records.filter((row) => issues.has(row.id)).map((row) => (
              <li key={row.id}>
                <button type="button" className="link"
                  onClick={() => document.getElementById(`edit-${row.id}`)?.focus()}>
                  {describeRecord(row)}
                </button>
              </li>
            ))}
          </ul>
        </Notice>
      )}

      <div className="review">
        <div>
          {removed && (
            <Notice tone="plain" icon="info">
              <p>Removed {describeRecord(removed.record)}.</p>
              <button type="button" className="button" id="undo-remove"
                onClick={() => {
                  dispatch({ type: "record-restored", ...removed });
                  focusNext.current = `edit-${removed.record.id}`;
                  setRemoved(null);
                  announce(`Put ${removed.record.code} back.`);
                }}>
                Undo
              </button>
            </Notice>
          )}
          {next.map(({ name, rows }) => (
            <section key={name} aria-label={name}>
              <table className="courses">
                <caption>
                  <h2>{name}</h2>
                  <span className="muted">
                    {rows.length} {rows.length === 1 ? "course" : "courses"},{" "}
                    {hoursText(rows.reduce((sum, row) => sum + row.hours, 0))}
                  </span>
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Course</th>
                    <th scope="col" className="number">Hours</th>
                    <th scope="col">Grade</th>
                    <th scope="col"><span className="sr-only">Edit</span></th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => editing === row.id ? (
                    <tr key={row.id}>
                      <td colSpan={4}>
                        <CourseForm record={row} id={row.id} onSave={save}
                          onCancel={() => close(row.id)} onRemove={() => remove(row)} />
                      </td>
                    </tr>
                  ) : (
                    <Fragment key={row.id}>
                      <tr className={issues.has(row.id) ? "has-notice" : undefined}>
                        <th scope="row">
                          <span className="code">{row.code}</span>
                          <span className="course-title">{row.title}</span>
                          <span className="course-meta">
                            {[row.term, ...marks(row)].filter(Boolean).join(" · ")}
                          </span>
                        </th>
                        <td className="number">{formatHours(row.hours)}</td>
                        <td>
                          {row.status === "in_progress" ? "In progress" : (row.grade ?? "None")}
                        </td>
                        <td className="row-actions">
                          <button type="button" className="button quiet" id={`edit-${row.id}`}
                            onClick={() => setEditing(row.id)}>
                            Edit{" "}<span className="sr-only">{describeRecord(row)}</span>
                          </button>
                        </td>
                      </tr>
                      {issues.has(row.id) && (
                        <tr className="notice-row">
                          <td colSpan={4}>
                            {issues.get(row.id)!.map((issue) => (
                              <RowNotice key={issue.code} row={row} issue={issue}
                                onEdit={() => setEditing(row.id)}
                                onDone={(message) => {
                                  focusNext.current = `edit-${row.id}`;
                                  announce(message);
                                }} />
                            ))}
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </section>
          ))}
          {adding ? (
            <div className="card">
              <CourseForm id={newRecordId(records)} onSave={save} onCancel={() => close("new")} />
            </div>
          ) : (
            <div className="actions">
              <button type="button" id="add-course" disabled={full}
                className={records.length ? "button" : "button primary"}
                onClick={() => setEditing("new")}>
                Add a course
              </button>
              <button type="button" className="button quiet" onClick={() => go("upload")}>
                {records.length ? "Upload another transcript" : "Upload a PDF instead"}
              </button>
              {full && <p className="muted">The list holds at most {MAX_RECORDS} courses.</p>}
            </div>
          )}
        </div>
        {records.length > 0 && <Totals printed={session.printed} records={records} />}
      </div>

      <div className="next-step">
        <button type="button" className="button primary" onClick={() => go("programs")}>
          {records.length ? "Next: choose your programs" : "Go on without courses"}
        </button>
      </div>
    </>
  );
}
