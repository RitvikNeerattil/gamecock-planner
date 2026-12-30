"use client";

import { useEffect, useId, useMemo, useRef, useState, type FormEvent } from "react";

import { ApiError, buildPlan, checkPlan } from "../api/client";
import type { PlannedTerm, PlanPreferences, PlanResult } from "../api/types";
import { useRequest } from "../api/use-request";
import { formatHours, hoursText } from "../domain/courses";
import {
  checkRequest, defaultPreferences, detailsOf, inOrder, itemsOf, MAX_ITEMS, MAX_LOCKS, newItemId, openTerms,
  OUTCOME, problemCount, shownTerms, termRange, toPlacement, waysOut, type ItemDetail, type PlanItem,
} from "../domain/plan";
import { usePlanner } from "../planner-context";
import { Icon } from "../ui/icons";
import { Notice } from "../ui/parts";
import { CatalogDate } from "../ui/provenance";
import { CodeField, DRAG_TYPE, PlanCard, readCode, type ItemActions } from "./plan-item";
import { PlanSettings } from "./plan-settings";

const HELP: Record<string, string> = {
  "catalog-unavailable": "The course catalog is not available right now. Try again in a minute.",
  "catalog-incomplete": "Choose another catalog year, or try again later.",
  "unknown-year": "This catalog year is not available. Choose another one.",
};

const DISCLAIMER = "This is an unofficial plan. Confirm it with your advisor. Meeting times and " +
  "seats are not checked.";
const UNDO_STEPS = 20;
const SLOW_AFTER = 5000;

function List({ title, items }: { title: string; items: readonly string[] }) {
  if (!items.length) return null;
  return (
    <div>
      <h3>{title}</h3>
      <ul className="explained">{items.map((item) => <li key={item}>{item}</li>)}</ul>
    </div>
  );
}

function Building({ onCancel }: { onCancel: () => void }) {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), SLOW_AFTER);
    return () => clearTimeout(timer);
  }, []);
  return (
    <div className="building">
      <progress aria-label="Building your plan" />
      <p>
        {slow
          ? "Still working. Harder plans take up to about 10 seconds."
          : "Building your plan. This usually takes a few seconds."}
      </p>
      <button type="button" className="button" onClick={onCancel}>Cancel</button>
    </div>
  );
}

interface Failure {
  title: string;
  text: string;
  blockers?: readonly string[];
  ways?: readonly string[];
}

function BuildFailure({ failure, kept }: { failure: Failure; kept: boolean }) {
  return (
    <Notice tone="error" icon="warning" title={failure.title} alert>
      <p>{failure.text}</p>
      {failure.blockers && failure.blockers.length > 0 && (
        <ul>{failure.blockers.map((blocker) => <li key={blocker}>{blocker}</li>)}</ul>
      )}
      {failure.ways && (
        <>
          <p>What you can change:</p>
          <ul>{failure.ways.map((way) => <li key={way}>{way}</li>)}</ul>
        </>
      )}
      {kept && <p>Your plan below is unchanged.</p>}
    </Notice>
  );
}

function Term({ term, items, answer, details, terms, actions, locked, onLock, onDrop }: {
  term: string; items: readonly PlanItem[]; answer: PlannedTerm | undefined;
  details: ReadonlyMap<string, ItemDetail>; terms: readonly string[]; actions: ItemActions;
  locked: boolean; onLock: () => void; onDrop: (id: string) => void;
}) {
  const [over, setOver] = useState(false);
  const title = `term-${term.replace(" ", "-")}`;
  const hours = items.reduce(
    (sum, item) => sum + (details.get(item.id)?.item.hours ?? item.hours ?? 0), 0,
  );
  return (
    <section aria-labelledby={title} className={over ? "plan-term plan-term-over" : "plan-term"}
      onDragOver={(event) => {
        if (!event.dataTransfer.types.includes(DRAG_TYPE)) return;
        event.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(event) => {
        setOver(false);
        const id = event.dataTransfer.getData(DRAG_TYPE);
        if (!id) return;
        event.preventDefault();
        onDrop(id);
      }}>
      <div className="plan-term-head">
        <h3 id={title} tabIndex={-1}>{term} <span className="muted">{hoursText(hours)}</span></h3>
        <div className="plan-controls">
          <button type="button" className="button quiet" aria-pressed={locked} onClick={onLock}>
            <Icon name="lock" />Lock term <span className="sr-only">{term}</span>
          </button>
        </div>
      </div>
      {locked && <p className="muted">Rebuilding leaves this term as it is.</p>}
      {answer && answer.problems.length > 0 && (
        <ul className="plan-problems">
          {answer.problems.map((problem) => (
            <li key={problem}><Icon name="warning" /><span>{problem}</span></li>
          ))}
        </ul>
      )}
      {items.length ? (
        <ul>
          {items.map((item) => (
            <PlanCard key={item.id} item={item} detail={details.get(item.id)} terms={terms}
              actions={actions} termLocked={locked} />
          ))}
        </ul>
      ) : <p className="muted">Nothing planned</p>}
    </section>
  );
}

function AddCourse({ terms, full, onAdd }: {
  terms: readonly string[]; full: boolean; onAdd: (course: string, term: string) => void;
}) {
  const [code, setCode] = useState("");
  const [term, setTerm] = useState(terms[0]!);
  const [error, setError] = useState(false);
  const id = useId();
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const course = readCode(code);
    setError(!course);
    if (!course) {
      (event.currentTarget as HTMLFormElement).querySelector("input")?.focus();
      return;
    }
    setCode("");
    onAdd(course, terms.includes(term) ? term : terms[0]!);
  };
  return (
    <form className="card plan-add" onSubmit={submit} noValidate aria-labelledby={`${id}-title`}>
      <h3 id={`${id}-title`}>Add a course</h3>
      <div className="field-grid">
        <CodeField label="Course code" value={code} error={error} onChange={setCode} />
        <div className="field">
          <label htmlFor={id}>Term</label>
          <select id={id} value={terms.includes(term) ? term : terms[0]}
            onChange={(event) => setTerm(event.target.value)}>
            {terms.map((option) => <option key={option}>{option}</option>)}
          </select>
        </div>
      </div>
      <div className="actions">
        <button type="submit" className="button" disabled={full}>Add to plan</button>
        {full && <p className="muted">A plan holds at most {MAX_ITEMS} items.</p>}
      </div>
    </form>
  );
}

/** What the plan still needs, in the order the student should look at it. */
function Summary({ result, items, details }: {
  result: PlanResult; items: readonly PlanItem[]; details: ReadonlyMap<string, ItemDetail>;
}) {
  const { tone, icon, title, text } = OUTCOME[result.outcome];
  const broken = items.filter((item) => {
    const detail = details.get(item.id);
    return detail?.current && detail.item.problems.length > 0;
  });
  const terms = result.terms.filter((term) => term.problems.length > 0);
  const rest = (
    <>
      <List title="Still to settle" items={result.open_items} />
      <List title="Good to know" items={result.warnings} />
    </>
  );
  // What is wrong stands apart from the points every plan leaves open.
  const apart = result.outcome !== "conditional" &&
    result.open_items.length + result.warnings.length > 0;
  return (
    <>
      <Notice tone={tone} icon={icon} title={title}>
        <p>{text}</p>
        {broken.length + terms.length > 0 && (
          <div>
            <h3>Does not fit</h3>
            <ul className="jump-list">
              {terms.map(({ term }) => (
                <li key={term}>
                  <button type="button" className="link" onClick={() => {
                    document.getElementById(`term-${term.replace(" ", "-")}`)?.focus();
                  }}>
                    {term}
                  </button>
                </li>
              ))}
              {broken.map((item) => (
                <li key={item.id}>
                  <button type="button" className="link" onClick={() => {
                    document.getElementById(`change-${item.id}`)?.focus();
                  }}>
                    {item.label}, {item.term}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        <List title="Has no place in the plan yet" items={result.unmet} />
        {!apart && rest}
      </Notice>
      {apart && <Notice tone="plain" icon="info">{rest}</Notice>}
    </>
  );
}

function totals(items: readonly PlanItem[], details: ReadonlyMap<string, ItemDetail>): string {
  const terms = new Set(items.map((item) => item.term)).size;
  const hours = items.reduce(
    (sum, item) => sum + (details.get(item.id)?.item.hours ?? item.hours ?? 0), 0,
  );
  return `${formatHours(hours)} hours in ${terms} ${terms === 1 ? "term" : "terms"}`;
}

export function PlanStep() {
  const { session, catalog, dispatch, go, announce } = usePlanner();
  const { year, programIds, records, attested, choices, plan, checked } = session;
  const audit = year && programIds.length
    ? { year, program_ids: programIds, records, attested, choices } : null;
  const suggested = useMemo(() => defaultPreferences(records, new Date()), [records]);
  const preferences = session.preferences ?? suggested;

  const [building, setBuilding] = useState(false);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [history, setHistory] = useState<(PlanItem[] | null)[]>([]);
  const build = useRef<AbortController>(undefined);
  /** What to say about the last edit once its check is back. */
  const edited = useRef<{ note: string; id: string | null }>(undefined);
  /** Where focus goes once the next render has put the element on the page. */
  const focusNext = useRef<string>(undefined);

  // Leaving the step stops the work. The answer would arrive on a page about something else.
  useEffect(() => () => build.current?.abort(), []);

  useEffect(() => {
    if (!focusNext.current) return;
    // A term can go away with its last item. The plan's own heading is always there.
    (document.getElementById(focusNext.current) ?? document.getElementById("plan-title"))?.focus();
    focusNext.current = undefined;
  });

  const request = audit && plan && checkRequest(audit, preferences, plan);
  const key = request && JSON.stringify(request);
  const stale = key !== null && checked?.key !== key;
  const check = useRequest(stale ? key : null, (signal) => checkPlan(request!, signal));
  const answer = stale && !check.loading && !check.error ? check.data : undefined;

  useEffect(() => {
    if (!answer || !key) return;
    dispatch({ type: "plan-checked", key, result: answer });
    const { note, id } = edited.current ?? { note: "Plan checked.", id: null };
    edited.current = undefined;
    const problems = plan?.flatMap((item) => {
      const detail = item.id === id ? detailsOf(plan, answer).get(item.id) : undefined;
      return detail?.item.problems ?? [];
    }) ?? [];
    const count = problemCount(answer);
    announce([
      note,
      ...problems,
      `${OUTCOME[answer.outcome].title}.`,
      count > 0 && `${count} ${count === 1 ? "place does" : "places do"} not fit.`,
    ].filter(Boolean).join(" "));
  }, [answer, key, plan, dispatch, announce]);

  const result = checked?.result;
  const details = useMemo(() => detailsOf(plan ?? [], result), [plan, result]);

  if (!audit) {
    return (
      <>
        <h1 id="step-title" tabIndex={-1}>Semester plan</h1>
        <p className="lede">Choose at least one program, and we can plan the terms you have left.</p>
        <button type="button" className="button primary" onClick={() => go("programs")}>
          Choose your programs
        </button>
      </>
    );
  }

  const stop = () => {
    build.current?.abort();
    build.current = undefined;
    setBuilding(false);
  };

  const run = async () => {
    if (build.current) return;
    const allowed = termRange(preferences);
    const locks = (plan ?? []).filter(
      (item) => item.locked || preferences.locked_terms.includes(item.term),
    );
    if (locks.length > MAX_LOCKS) {
      setFailure({
        title: "Too many locks", text: `You can lock at most ${MAX_LOCKS} items. Unlock some.`,
      });
      return;
    }
    const outside = locks.filter((item) => !allowed.includes(item.term));
    if (outside.length) {
      setFailure({
        title: "Some locks are outside your terms",
        text: `Your limits allow ${allowed[0]} to ${allowed.at(-1)}` +
          `${preferences.include_summers ? "" : ", without summers"}. These are locked elsewhere:`,
        blockers: outside.map((item) => `${item.label}, ${item.term}`),
        ways: ["Unlock or move them.", "Change the first term, the number of terms or summers."],
      });
      return;
    }
    const controller = new AbortController();
    build.current = controller;
    setBuilding(true);
    setFailure(null);
    announce("Building your plan.");
    try {
      const built = await buildPlan(
        {
          audit,
          preferences: {
            ...preferences,
            locked_terms: preferences.locked_terms.filter((term) => allowed.includes(term)),
          },
          locked: locks.map(toPlacement),
        },
        controller.signal,
      );
      if (controller.signal.aborted) return;
      if (built.outcome === "infeasible" || built.outcome === "search_limit") {
        const { title, text } = OUTCOME[built.outcome];
        setFailure({
          title,
          text: built.blockers.length || built.outcome === "search_limit"
            ? text : "The published requirements and your settings do not fit together.",
          blockers: built.blockers,
          ways: built.outcome === "infeasible" ? waysOut(built.blockers, preferences) : undefined,
        });
        announce("");
        return;
      }
      // Items held only by their term go free again when the term is unlocked.
      const place = (item: PlanItem) => `${item.course ?? item.requirement} ${item.term}`;
      const own = new Set(locks.filter((item) => item.locked).map(place));
      const items = itemsOf(built).map((item) => ({
        ...item, locked: item.locked && own.has(place(item)),
      }));
      if (plan) setHistory((past) => [...past.slice(1 - UNDO_STEPS), plan]);
      dispatch({
        type: "plan-built", preferences, plan: items, result: built,
        key: JSON.stringify(checkRequest(audit, preferences, items)),
      });
      focusNext.current = "plan-title";
      announce(`Your plan is ready: ${totals(items, detailsOf(items, built))}. ` +
        `${OUTCOME[built.outcome].title}.`);
    } catch (error) {
      if (controller.signal.aborted) return;
      const known = error instanceof ApiError ? error : null;
      setFailure({
        title: "We could not build a plan",
        text: `${known?.message ?? "Something went wrong."} ${HELP[known?.code ?? ""] ?? ""}`.trim(),
      });
      announce("");
    } finally {
      if (build.current === controller) stop();
    }
  };

  const cancel = () => {
    stop();
    announce("Stopped building.");
    document.getElementById("build-plan")?.focus();
  };

  /** Every edit goes through here: it can be undone, and it is checked and announced. */
  const edit = (next: PlanItem[], note: string, focus: string, id: string | null = null) => {
    if (build.current) stop();
    setFailure(null);
    setHistory((past) => [...past.slice(1 - UNDO_STEPS), plan]);
    dispatch({ type: "plan-edited", plan: next });
    edited.current = { note, id };
    focusNext.current = focus;
    announce(`${note} Checking the plan.`);
  };

  const undo = () => {
    const previous = history.at(-1);
    if (previous === undefined) return;
    if (build.current) stop();
    setHistory(history.slice(0, -1));
    dispatch({ type: "plan-edited", plan: previous });
    edited.current = { note: "Undid the last change.", id: null };
    announce("Undid the last change.");
    if (history.length === 1) focusNext.current = "plan-title";
  };

  const items = plan ?? [];
  const swap = (item: PlanItem, changes: Partial<PlanItem>) =>
    items.map((other) => (other.id === item.id ? { ...item, ...changes } : other));

  const actions: ItemActions = {
    move: (item, term) => edit(
      swap(item, { term }), `Moved ${item.label} to ${term}.`, `change-${item.id}`, item.id,
    ),
    lock: (item) => {
      if (build.current) stop();
      dispatch({ type: "plan-edited", plan: swap(item, { locked: !item.locked }) });
      announce(item.locked
        ? `Unlocked ${item.label}.`
        : `Locked ${item.label} in ${item.term}. It stays there when you rebuild.`);
    },
    replace: (item, course) => edit(
      swap(item, { course, requirement: null, label: course, hours: null }),
      `${course} takes the place of ${item.label} in ${item.term}.`, `change-${item.id}`, item.id,
    ),
    remove: (item) => edit(
      items.filter((other) => other.id !== item.id),
      `Removed ${item.label} from ${item.term}.`,
      `term-${item.term.replace(" ", "-")}`,
    ),
  };

  const add = (course: string, term: string) => {
    const id = newItemId(items);
    edit(
      [...items, {
        id, course, requirement: null, label: course, hours: null, term, locked: false,
      }],
      `Added ${course} to ${term}.`, `change-${id}`, id,
    );
  };

  const held = preferences.locked_terms;
  const lockTerm = (term: string) => {
    if (build.current) stop();
    const locked = held.includes(term);
    dispatch({
      type: "preferences-set",
      preferences: {
        ...preferences,
        locked_terms: locked ? held.filter((other) => other !== term) : inOrder([...held, term]),
      },
    });
    announce(locked
      ? `Unlocked ${term}.` : `Locked ${term}. Rebuilding leaves it as it is.`);
  };

  const shown = plan ? shownTerms(items, preferences) : [];
  const locks = items.filter((item) => item.locked && !held.includes(item.term)).length +
    shown.filter((term) => held.includes(term)).length;
  const terms = openTerms(items, preferences);
  const updated = result?.data_updated_at ??
    catalog.meta?.years.find((entry) => entry.year === year)?.updated_at;

  return (
    <>
      <h1 id="step-title" tabIndex={-1}>Semester plan</h1>
      <Notice tone="review" icon="advisor" title="Verify with your advisor">
        <p>
          {result?.disclaimer ?? DISCLAIMER}
          {updated && <> Catalog data for {year}, last updated <CatalogDate value={updated} />.</>}
        </p>
      </Notice>
      <PlanSettings value={preferences} suggestedStart={suggested.start_term}
        onChange={(value: PlanPreferences) => {
          if (build.current) stop();
          dispatch({ type: "preferences-set", preferences: value });
        }} />
      <div className="actions">
        <button type="button" id="build-plan" className="button primary" onClick={run}
          aria-disabled={building || undefined}>
          {!plan ? "Build my plan"
            : locks ? `Rebuild around my ${locks === 1 ? "lock" : `${locks} locks`}`
              : "Build a new plan"}
        </button>
        {plan && (
          <p className="muted">
            {locks
              ? "Locked items and terms stay as they are. Everything else may move."
              : "This replaces the plan below. Lock an item to keep it in its term."}
          </p>
        )}
      </div>
      {building && <Building onCancel={cancel} />}
      {failure && <BuildFailure failure={failure} kept={plan !== null} />}

      {plan && (
        <section className="plan" aria-labelledby="plan-title" aria-busy={stale}>
          <div className="plan-header">
            <h2 id="plan-title" tabIndex={-1}>
              Your plan <span className="muted">{totals(items, details)}</span>
            </h2>
            {stale && !check.error && <p className="working">Checking…</p>}
            {history.length > 0 && (
              <button type="button" className="button undo" onClick={undo}>Undo last change</button>
            )}
          </div>
          {check.error ? (
            <Notice tone="error" icon="warning" title="We could not check this plan" alert>
              <p>
                {check.error.message}{" "}
                {HELP[check.error.code] ?? "The notes below may be out of date."}
              </p>
              <button type="button" className="button" onClick={check.retry}>Try again</button>
            </Notice>
          ) : result && (
            items.length === 0 && result.outcome === "complete"
              ? (
                <Notice tone="ok" icon="check" title="Nothing left to plan">
                  <p>Your finished courses and those in progress cover every requirement.</p>
                </Notice>
              )
              : <Summary result={result} items={items} details={details} />
          )}
          <div className="plan-terms">
            {shown.map((term) => (
              <Term key={term} term={term} terms={terms} details={details} actions={actions}
                locked={held.includes(term)} onLock={() => lockTerm(term)}
                items={items.filter((item) => item.term === term)}
                answer={stale ? undefined : result?.terms.find((entry) => entry.term === term)}
                onDrop={(id) => {
                  const item = items.find((other) => other.id === id);
                  if (item && item.term !== term) actions.move(item, term);
                }} />
            ))}
          </div>
          <AddCourse terms={terms} full={items.length >= MAX_ITEMS} onAdd={add} />
          <div className="next-step">
            <button type="button" className="button" onClick={() => window.print()}>
              Print this plan
            </button>
          </div>
        </section>
      )}
    </>
  );
}
