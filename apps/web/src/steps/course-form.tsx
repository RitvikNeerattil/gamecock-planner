"use client";

import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";

import { ApiError, getCourse } from "../api/client";
import type { CourseRecord, Origin } from "../api/types";
import { normalizeCode, SEASONS } from "../domain/courses";
import { classify, gradeChoices } from "../domain/grades";
import { usePlanner } from "../planner-context";

const IN_PROGRESS = "in-progress";

export const ORIGIN_LABELS: Record<Origin, string> = {
  usc: "This university",
  transfer: "Transfer from another school",
  exam: "AP, IB, CLEP or another exam",
};

interface Fields {
  code: string;
  title: string;
  hours: string;
  origin: Origin;
  grade: string;
  season: string;
  year: string;
  superseded: boolean;
  forgiven: boolean;
}

function fieldsOf(record?: CourseRecord): Fields {
  const [season = "", year = ""] = record?.term?.split(" ") ?? [];
  return {
    code: record?.code ?? "",
    title: record?.title ?? "",
    hours: record ? String(record.hours) : "3",
    origin: record?.origin ?? "usc",
    grade: record?.status === "in_progress" ? IN_PROGRESS : (record?.grade ?? ""),
    season,
    year,
    superseded: record?.superseded ?? false,
    forgiven: record?.excluded_from_gpa ?? false,
  };
}

type Errors = Partial<Record<"code" | "hours" | "grade" | "season" | "year", string>>;

function check(fields: Fields): Errors {
  const errors: Errors = {};
  if (!normalizeCode(fields.code)) {
    errors.code = "Enter a subject and number, such as CSCE 145. For transfer credit without a match, use MATH 1XX.";
  }
  const hours = Number(fields.hours);
  if (!/^\d+(\.\d{1,3})?$/.test(fields.hours.trim()) || hours > 30) {
    errors.hours = "Enter the credit hours as a number from 0 to 30.";
  }
  if (!fields.grade) errors.grade = "Choose a grade, or “In progress”.";
  if (fields.season && !fields.year.trim()) errors.year = "Enter the year of this term.";
  else if (fields.year.trim() && !/^(19|20)\d{2}$/.test(fields.year.trim())) {
    errors.year = "Enter a four-digit year, such as 2025.";
  }
  if (!fields.season && fields.year.trim()) errors.season = "Choose the term for this year.";
  return errors;
}

function Field({ label, error, hint, children }: {
  label: string; error?: string; hint?: string;
  children: (props: {
    id: string; "aria-invalid"?: true; "aria-describedby"?: string;
  }) => ReactNode;
}) {
  const id = useId();
  const note = error ?? hint;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children({
        id,
        "aria-invalid": error ? true : undefined,
        "aria-describedby": note ? `${id}-note` : undefined,
      })}
      {note && <p id={`${id}-note`} className={error ? "field-error" : "field-hint"}>{note}</p>}
    </div>
  );
}

export function CourseForm({ record, id, onSave, onCancel, onRemove }: {
  record?: CourseRecord;
  /** The id a new record gets. */
  id: string;
  onSave: (record: CourseRecord) => void;
  onCancel: () => void;
  onRemove?: () => void;
}) {
  const [fields, setFields] = useState(() => fieldsOf(record));
  const [errors, setErrors] = useState<Errors>({});
  const [found, setFound] = useState("");
  const { year } = usePlanner().catalog;
  const form = useRef<HTMLFormElement>(null);
  const title = useId();

  useEffect(() => {
    form.current?.querySelector("input")?.focus();
  }, []);

  const set = <K extends keyof Fields>(key: K, value: Fields[K]) =>
    setFields((current) => ({ ...current, [key]: value }));

  /** Only when asked. Looking up every code while typing would send the list course by course. */
  const lookUp = async () => {
    const code = normalizeCode(fields.code);
    if (!code || !year) {
      setErrors({ code: check({ ...fields, code: fields.code }).code });
      return;
    }
    setFound("Looking it up…");
    try {
      const course = await getCourse(code, year);
      setFields((current) => ({
        ...current, code, title: course.title, hours: String(course.hours.min),
      }));
      setFound(`Filled in ${course.title}. Check the hours.`);
    } catch (error) {
      const unknown = error instanceof ApiError && ["unknown-course", "invalid-request"].includes(error.code);
      setFound(unknown
        ? `${code} is not in the ${year} catalog. You can still add it, but it may not count.`
        : "The catalog did not answer. Enter the title and hours yourself.");
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const found = check(fields);
    setErrors(found);
    if (Object.keys(found).length) {
      // After the invalid state renders, send the student to the first field to fix.
      requestAnimationFrame(() =>
        form.current?.querySelector<HTMLElement>("[aria-invalid]")?.focus());
      return;
    }
    const running = fields.grade === IN_PROGRESS;
    onSave({
      id,
      code: normalizeCode(fields.code)!,
      title: fields.title.trim(),
      hours: Number(fields.hours),
      origin: fields.origin,
      grade: running ? null : fields.grade,
      status: running ? "in_progress" : classify(fields.grade, fields.origin),
      term: fields.season ? `${fields.season} ${fields.year.trim()}` : null,
      superseded: !running && fields.superseded,
      excluded_from_gpa: !running && fields.origin === "usc" && fields.forgiven,
    });
  };

  const choices = gradeChoices(fields.origin);
  const unknown = fields.grade && fields.grade !== IN_PROGRESS &&
    !choices.some((choice) => choice.value === fields.grade);

  return (
    <form ref={form} className="course-form" onSubmit={submit} noValidate aria-labelledby={title}>
      <h3 id={title}>{record ? `Edit ${record.code}` : "Add a course"}</h3>
      <div className="field-grid">
        <Field label="Course code" error={errors.code} hint="Such as CSCE 145">
          {(props) => (
            <input {...props} type="text" className="code" value={fields.code} maxLength={20}
              autoComplete="off" autoCapitalize="characters" spellCheck={false} required
              onChange={(event) => set("code", event.target.value)} />
          )}
        </Field>
        <Field label="Title (optional)">
          {(props) => (
            <input {...props} type="text" value={fields.title} maxLength={200} autoComplete="off"
              onChange={(event) => set("title", event.target.value)} />
          )}
        </Field>
        <Field label="Credit hours" error={errors.hours}>
          {(props) => (
            <input {...props} type="text" inputMode="decimal" value={fields.hours} required
              autoComplete="off" onChange={(event) => set("hours", event.target.value)} />
          )}
        </Field>
        <Field label="Where you earned it">
          {(props) => (
            <select {...props} value={fields.origin}
              onChange={(event) => {
                const origin = event.target.value as Origin;
                setFields((current) => ({
                  ...current,
                  origin,
                  // A grade from one list means something else, or nothing, in the other.
                  grade: current.grade === IN_PROGRESS ||
                    gradeChoices(origin).some((choice) => choice.value === current.grade)
                    ? current.grade : "",
                }));
              }}>
              {Object.entries(ORIGIN_LABELS).map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Grade" error={errors.grade}>
          {(props) => (
            <select {...props} value={fields.grade} required
              onChange={(event) => set("grade", event.target.value)}>
              <option value="">Choose a grade</option>
              <option value={IN_PROGRESS}>In progress</option>
              {unknown && <option value={fields.grade}>{fields.grade} (not known yet)</option>}
              {choices.map((choice) => (
                <option key={choice.value} value={choice.value}>{choice.label}</option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Term" error={errors.season}>
          {(props) => (
            <select {...props} value={fields.season}
              onChange={(event) => set("season", event.target.value)}>
              <option value="">Not known</option>
              {SEASONS.map((season) => <option key={season}>{season}</option>)}
            </select>
          )}
        </Field>
        <Field label="Year" error={errors.year}>
          {(props) => (
            <input {...props} type="text" inputMode="numeric" value={fields.year} maxLength={4}
              autoComplete="off" onChange={(event) => set("year", event.target.value)} />
          )}
        </Field>
      </div>
      <div className="actions">
        <button type="button" className="button" onClick={lookUp} disabled={!year}>
          Fill in title and hours
        </button>
        <p role="status" className="muted">{found}</p>
      </div>
      {fields.grade !== IN_PROGRESS && (
        <div className="checks">
          <label className="check">
            <input type="checkbox" checked={fields.superseded}
              onChange={(event) => set("superseded", event.target.checked)} />
            <span>I repeated this course later, so this attempt earns no credit</span>
          </label>
          {fields.origin === "usc" && (
            <label className="check">
              <input type="checkbox" checked={fields.forgiven}
                onChange={(event) => set("forgiven", event.target.checked)} />
              <span>Grade forgiveness was applied, so leave it out of my GPA</span>
            </label>
          )}
        </div>
      )}
      <div className="actions">
        <button type="submit" className="button primary">
          {record ? "Save changes" : "Add course"}
        </button>
        <button type="button" className="button" onClick={onCancel}>Cancel</button>
        {onRemove && (
          <button type="button" className="button quiet danger" onClick={onRemove}>
            Remove course
          </button>
        )}
      </div>
    </form>
  );
}
