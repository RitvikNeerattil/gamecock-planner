"use client";

import { useId, type ReactNode } from "react";

import type { PlanPreferences } from "../api/types";
import {
  HOURS_RANGE, startOptions, SUMMER_HOURS_RANGE, TERMS_RANGE,
} from "../domain/plan";

function Choice({ label, hint, value, options, onChange }: {
  label: string; hint?: ReactNode; value: string; options: readonly string[];
  onChange: (value: string) => void;
}) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} value={value} aria-describedby={hint ? `${id}-hint` : undefined}
        onChange={(event) => onChange(event.target.value)}>
        {options.map((option) => <option key={option}>{option}</option>)}
      </select>
      {hint && <p id={`${id}-hint`} className="field-hint">{hint}</p>}
    </div>
  );
}

const numbers = ({ min, max }: { min: number; max: number }) =>
  Array.from({ length: max - min + 1 }, (_, index) => String(min + index));

/** Lists only, so nothing can be typed wrong and nothing is required. */
export function PlanSettings({ value, suggestedStart, onChange }: {
  value: PlanPreferences; suggestedStart: string; onChange: (value: PlanPreferences) => void;
}) {
  const set = (change: Partial<PlanPreferences>) => onChange({ ...value, ...change });
  return (
    <fieldset className="plan-settings">
      <legend>Your limits</legend>
      <div className="field-grid">
        <Choice label="First term to plan" value={value.start_term}
          options={startOptions(suggestedStart, value.start_term)}
          hint="Courses in progress in this term use up its hours."
          onChange={(start_term) => set({ start_term })} />
        <Choice label="Most hours in a fall or spring" value={String(value.max_hours)}
          options={numbers(HOURS_RANGE)}
          hint={value.max_hours > 18
            ? "Over 18 hours may need permission. Ask your advisor." : undefined}
          onChange={(hours) => set({ max_hours: Number(hours) })} />
        <Choice label="Most terms" value={String(value.max_terms)} options={numbers(TERMS_RANGE)}
          hint="The plan uses as few as it can."
          onChange={(terms) => set({ max_terms: Number(terms) })} />
        <div>
          <label className="check">
            <input type="checkbox" checked={value.include_summers}
              onChange={(event) => set({ include_summers: event.target.checked })} />
            <span>Use summer terms</span>
          </label>
          {value.include_summers && (
            <Choice label="Most hours in a summer" value={String(value.max_summer_hours)}
              options={numbers(SUMMER_HOURS_RANGE)}
              onChange={(hours) => set({ max_summer_hours: Number(hours) })} />
          )}
        </div>
      </div>
    </fieldset>
  );
}
