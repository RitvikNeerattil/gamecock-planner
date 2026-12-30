"use client";

import { useEffect, useId, useMemo, useState } from "react";

import { auditDegree } from "../api/client";
import type { AppliedCourse, AuditNode, AuditStatus, ProgramAudit } from "../api/types";
import { useRequest } from "../api/use-request";
import {
  advisorItems, hoursLeft, isDone, keysInside, needsAdvisor, nodeKey, pickablePaths, readableWarning,
  sectionsOf, sectionStatus, splitOptions, STATUS, withoutWrappers, type Section,
} from "../domain/audit";
import { formatHours, hoursText } from "../domain/courses";
import { usePlanner } from "../planner-context";
import { CourseCode } from "../ui/course-details";
import { Icon } from "../ui/icons";
import { Badge, Disclosure, Notice } from "../ui/parts";
import { CatalogDate, Sources } from "../ui/provenance";
import { TrustBadge } from "../ui/trust";

function StatusBadge({ status, left = 0 }: { status: AuditStatus; left?: number }) {
  const { label, tone, icon } = STATUS[status];
  return (
    <Badge tone={tone} icon={icon}>
      {left > 0 && label === "Remaining" ? `${label}, ${hoursText(left)}` : label}
    </Badge>
  );
}

function Applied({ uses }: { uses: readonly AppliedCourse[] }) {
  return (
    <ul className="applied" aria-label="Courses counted here">
      {uses.map((use) => (
        <li key={use.record_id}>
          <CourseCode code={use.code} />{" "}
          {use.counts_for_hours ? hoursText(use.hours) : "reused, adds 0 extra hours"}
          {use.in_progress && ", in progress"}
        </li>
      ))}
    </ul>
  );
}

function Attest({ node, programId }: { node: AuditNode; programId: string }) {
  const { session, dispatch } = usePlanner();
  const key = nodeKey(programId, node);
  const checked = session.attested.includes(key);
  return (
    <fieldset className="attest">
      <legend>{node.remaining ?? node.label}</legend>
      <label className="check">
        <input type="checkbox" checked={checked}
          onChange={(event) => dispatch({ type: "attested", key, value: event.target.checked })} />
        <span>Yes, I confirm this</span>
      </label>
    </fieldset>
  );
}

function PathPicker({ node, programId }: { node: AuditNode; programId: string }) {
  const { session, dispatch } = usePlanner();
  const name = useId();
  const paths = pickablePaths(node);
  if (!paths.length) return null;
  const siblings = node.children.map((child) => nodeKey(programId, child));
  const picked = siblings.find((key) => session.choices.includes(key)) ?? null;
  // A pick inside another option would contradict this one.
  const pick = (key: string | null) =>
    dispatch({ type: "choice-made", siblings: keysInside(node, programId), key });
  return (
    <Disclosure summary={picked ? "Change the option you picked" : "Pick the option you want"}>
      <fieldset className="picker">
        <legend>{node.label}: which option should the audit use?</legend>
        <label className="check">
          <input type="radio" name={name} checked={picked === null} onChange={() => pick(null)} />
          <span>Whichever fits my courses best</span>
        </label>
        {paths.map((path) => {
          const key = nodeKey(programId, path);
          return (
            <label className="check" key={key}>
              <input type="radio" name={name} checked={picked === key} onChange={() => pick(key)} />
              <span>{path.label}</span>
            </label>
          );
        })}
      </fieldset>
    </Disclosure>
  );
}

const MORE_LABEL = {
  settled: (count: number) => `${count} other ${count === 1 ? "option" : "options"}, not needed`,
  picked: (count: number) => `${count} other ${count === 1 ? "option" : "options"}, not picked`,
  long: (count: number) => `Show ${count} options`,
};

/** The student's own hours beside the label, when the row's course is the one it names. */
function sameCourse(node: AuditNode): AppliedCourse | null {
  const [use, ...others] = node.applied;
  return use && !others.length && use.code === node.label ? use : null;
}

function gapText(node: AuditNode): string | null {
  if (!node.remaining || node.type === "attest") return null;
  // The rows below, the badge or the label itself already say these.
  if (node.type === "all" || node.status === "in_progress") {
    return node.type !== "all" && node.remaining.includes(" with ") ? node.remaining : null;
  }
  if (node.type === "course" && node.remaining.startsWith(`Take ${node.label}`)) {
    return node.remaining.slice(`Take ${node.label}`.length).replace(/^\.$|\.$/, "").trim() || null;
  }
  return node.remaining.replace(/^Needs advisor review\. /, "").replace(/ below\.$/, ".");
}

function Children({ node, programId, spare }: {
  node: AuditNode; programId: string; spare: boolean;
}) {
  const { session } = usePlanner();
  const { shown, more, reason } = splitOptions(node, programId, session.choices);
  return (
    <>
      {shown.length > 0 && (
        <ul className="requirements">
          {shown.map((child) => (
            <Requirement key={child.id} node={child} programId={programId}
              spare={spare || (node.type === "any" && !isDone(node) && reason !== "picked")} />
          ))}
        </ul>
      )}
      {more.length > 0 && (
        <Disclosure summary={MORE_LABEL[reason](more.length)}>
          <ul className="requirements">
            {more.map((child) => (
              <Requirement key={child.id} node={child} programId={programId} spare />
            ))}
          </ul>
        </Disclosure>
      )}
    </>
  );
}

function Requirement({ node: whole, programId, spare = false }: {
  node: AuditNode; programId: string;
  /** One of several options: the student does not need it, or has not picked it. */
  spare?: boolean;
}) {
  const node = withoutWrappers(whole);
  const own = sameCourse(node);
  const gap = gapText(node);
  const quiet = (spare || node.optional) && !isDone(node);
  if (quiet && node.children.length > 0 && node.hours_applied === 0) {
    return (
      <li className="requirement">
        <Disclosure summary={
          <>
            {node.label}
            {node.hours_required != null && (
              <span className="muted"> {hoursText(node.hours_required)}</span>
            )}
          </>
        }>
          {gap && <p className="gap">{gap}</p>}
          <Children node={node} programId={programId} spare />
        </Disclosure>
      </li>
    );
  }
  const inline = node.type === "course" && node.applied.length === 0;
  return (
    <li className="requirement">
      <div className="requirement-line">
        <span className="requirement-label">
          {node.type === "course" && (own || node.label === node.suggestions[0])
            ? <CourseCode code={node.label} /> : node.label}
          {own && (
            <span className="muted">
              {" "}{own.counts_for_hours ? hoursText(own.hours) : "reused, adds 0 extra hours"}
            </span>
          )}
          {inline && gap && <span className="muted"> {gap}</span>}
        </span>
        {quiet
          ? node.optional && <span className="muted">Optional</span>
          : <StatusBadge status={node.status} left={hoursLeft(node)} />}
      </div>
      {!own && node.applied.length > 0 && <Applied uses={node.applied} />}
      {node.used_fallback && (
        <Badge tone="review" icon="swap">Published substitution used, confirm with your advisor</Badge>
      )}
      {!inline && gap && <p className="gap">{gap}</p>}
      {node.type !== "course" && node.suggestions.length > 0 && (
        <p className="examples">
          For example{" "}
          {node.suggestions.map((code, index) => (
            <span key={code}>{index > 0 && ", "}<CourseCode code={code} /></span>
          ))}
        </p>
      )}
      {node.note && <p className="muted">{node.note}</p>}
      {node.type === "attest" && <Attest node={node} programId={programId} />}
      <PathPicker node={node} programId={programId} />
      <Children node={node} programId={programId} spare={spare} />
    </li>
  );
}

function SectionPanel({ section, programId }: { section: Section; programId: string }) {
  const status = sectionStatus(section);
  // Finished sections start closed. After that only the student opens or closes them.
  const [open, setOpen] = useState(() => status !== "complete");
  const body = useId();
  const applied = section.roots.reduce((sum, node) => sum + node.hours_applied, 0);
  return (
    <section className="panel">
      <h3>
        <button type="button" aria-expanded={open} aria-controls={body}
          onClick={() => setOpen(!open)}>
          <Icon name="chevron" />
          <span className="panel-title">{section.title}</span>
          <span className="panel-hours">{hoursText(applied)} counted</span>
          <StatusBadge status={status} left={section.hoursLeft} />
        </button>
      </h3>
      <ul id={body} className="requirements" hidden={!open}>
        {section.nodes.map((node) => (
          <Requirement key={node.id} node={node} programId={programId} />
        ))}
      </ul>
    </section>
  );
}

function RuleStatus({ met, running }: { met: boolean | null; running?: boolean }) {
  if (met === null) return <Badge tone="review" icon="advisor">Ask your advisor</Badge>;
  if (met) return <Badge tone="ok" icon="check">Met</Badge>;
  return running
    ? <Badge tone="progress" icon="clock">In progress</Badge>
    : <Badge tone="plain" icon="open">Not met yet</Badge>;
}

function Rules({ program }: { program: ProgramAudit }) {
  return (
    <div className="rules">
      <table>
        <caption>Hours</caption>
        <thead>
          <tr>
            <th scope="col">Rule</th>
            <th scope="col" className="number">Earned</th>
            <th scope="col" className="number">Needed</th>
            <th scope="col">Status</th>
          </tr>
        </thead>
        <tbody>
          {program.hours.map((rule) => (
            <tr key={rule.label}>
              <th scope="row">{rule.label}</th>
              <td className="number">
                {formatHours(rule.earned)}
                {rule.in_progress > 0 && (
                  <span className="muted">{" "}+ {formatHours(rule.in_progress)} in progress</span>
                )}
              </td>
              <td className="number">{formatHours(rule.required)}</td>
              <td>
                <RuleStatus met={rule.met}
                  running={rule.earned + rule.in_progress >= rule.required} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {program.gpa.length > 0 && (
        <table>
          <caption>Grades</caption>
          <thead>
            <tr>
              <th scope="col">Rule</th>
              <th scope="col" className="number">Yours</th>
              <th scope="col" className="number">Needed</th>
              <th scope="col">Status</th>
            </tr>
          </thead>
          <tbody>
            {program.gpa.map((rule) => (
              <tr key={rule.label}>
                <th scope="row">{rule.label}</th>
                <td className="number">{rule.actual?.toFixed(2) ?? "–"}</td>
                <td className="number">{rule.minimum.toFixed(2)}</td>
                <td>
                  {rule.met === null && !needsAdvisor(rule, program)
                    ? <Badge tone="plain" icon="info">No grades yet</Badge>
                    : <RuleStatus met={rule.met} />}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

/** Drawn with SVG attributes, because a strict CSP blocks style attributes in served HTML. */
function HoursBar({ rule }: { rule: ProgramAudit["hours"][number] }) {
  const total = Math.max(rule.required, 1);
  const earned = Math.min(rule.earned, total);
  const running = Math.min(rule.in_progress, total - earned);
  const left = Math.max(0, rule.required - rule.earned - rule.in_progress);
  return (
    <div className="hours-bar">
      <p>
        <strong>{formatHours(rule.earned)}</strong> of {formatHours(rule.required)}{" "}
        {rule.label.toLowerCase()} earned
        {rule.in_progress > 0 && `, ${formatHours(rule.in_progress)} in progress`}
        {left > 0 && `, ${formatHours(left)} to go`}
      </p>
      <svg viewBox={`0 0 ${total} 1`} preserveAspectRatio="none" aria-hidden="true">
        <rect className="bar-earned" width={earned} height="1" />
        <rect className="bar-running" x={earned} width={running} height="1" />
      </svg>
    </div>
  );
}

function ProgramReport({ program }: { program: ProgramAudit }) {
  const { session } = usePlanner();
  const title = `program-${program.program_id}`;
  const items = advisorItems(program, session.choices);
  const [degree] = program.hours;
  return (
    <section className="program" aria-labelledby={title}>
      <header className="program-header">
        <h2 id={title} tabIndex={-1}>{program.title}</h2>
        <div className="badges">
          <StatusBadge status={program.status} />
          <TrustBadge trust={program.trust} />
        </div>
        {program.trust_note && <p className="muted">{program.trust_note}</p>}
        {degree && <HoursBar rule={degree} />}
      </header>
      {items.length > 0 && (
        <Notice tone="review" icon="advisor"
          title={`Ask your advisor about ${items.length === 1 ? "this" : `these ${items.length} points`}`}>
          <ul>
            {items.map((item, index) => (
              <li key={index}><strong>{item.label}:</strong> {item.text}</li>
            ))}
          </ul>
        </Notice>
      )}
      <Rules program={program} />
      {program.overlays_used > 0 && (
        <p className="muted">
          {program.overlays_used === 1 ? "1 course meets" : `${program.overlays_used} courses meet`}
          {" "}two Carolina Core areas at once. Its hours count once.
        </p>
      )}
      {sectionsOf(program).map((section) => (
        <SectionPanel key={section.title} section={section} programId={program.program_id} />
      ))}
      <Sources sources={program.sources} />
    </section>
  );
}

const HELP: Record<string, string> = {
  "invalid-audit": "Check your programs, your answers and the options you picked.",
  "unknown-year": "This catalog year is not available. Choose another one.",
  "catalog-unavailable": "The course catalog is not available right now. Try again in a minute.",
  "catalog-incomplete": "The rules for this catalog year are not available right now.",
};

export function AuditStep() {
  const { session, dispatch, go, announce } = usePlanner();
  const { year, programIds, records, attested, choices } = session;
  const request = year && programIds.length
    ? { year, program_ids: programIds, records, attested, choices } : null;
  const { data, error, loading, retry } = useRequest(
    request && JSON.stringify(request),
    (signal) => auditDegree(request!, signal),
  );

  const summary = useMemo(
    () => data?.programs.map((program) =>
      `${program.title}: ${STATUS[program.status].label}.`).join(" "),
    [data],
  );
  useEffect(() => {
    if (summary) announce(`Audit ready. ${summary}`);
  }, [summary, data, announce]);

  if (!request) {
    return (
      <>
        <h1 id="step-title" tabIndex={-1}>Degree audit</h1>
        <p className="lede">Choose at least one program, and the audit appears here.</p>
        <button type="button" className="button primary" onClick={() => go("programs")}>
          Choose your programs
        </button>
      </>
    );
  }

  return (
    <>
      <h1 id="step-title" tabIndex={-1}>Degree audit</h1>
      <Notice tone="review" icon="advisor" title="Verify with your advisor">
        <p>
          {data?.disclaimer ?? "This is an unofficial audit. Confirm requirements with your advisor."}
          {data && <> Catalog data for {data.year}, last updated{" "}
            <CatalogDate value={data.data_updated_at} />.</>}
        </p>
      </Notice>
      {records.length === 0 && (
        <Notice tone="plain" icon="info">
          <p>Your course list is empty, so this shows everything the program asks for.</p>
          <button type="button" className="button" onClick={() => go("review")}>Add courses</button>
        </Notice>
      )}
      {error && (
        <Notice tone="error" icon="warning" title="We could not run the audit" alert>
          <p>{error.message} {HELP[error.code]}</p>
          <div className="actions">
            <button type="button" className="button" onClick={retry}>Try again</button>
            <button type="button" className="button" onClick={() => go("programs")}>
              Change programs
            </button>
            {(attested.length > 0 || choices.length > 0) && (
              <button type="button" className="button"
                onClick={() => dispatch({ type: "answers-cleared" })}>
                Clear my answers and picked options
              </button>
            )}
          </div>
        </Notice>
      )}
      {loading && <p className="working">{data ? "Updating the audit…" : "Running the audit…"}</p>}
      {data && !error && (
        <div aria-busy={loading}>
          {data.programs.length > 1 && (
            <ul className="jump-list">
              {data.programs.map((program) => (
                <li key={program.program_id}>
                  <button type="button" className="link" onClick={() => {
                    const title = document.getElementById(`program-${program.program_id}`);
                    title?.focus();
                    title?.scrollIntoView();
                  }}>
                    {program.title}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {data.warnings.length > 0 && (
            <Notice tone="plain" icon="info" title="Things to check">
              <ul>
                {data.warnings.map((warning) => (
                  <li key={warning}>{readableWarning(warning, records)}</li>
                ))}
              </ul>
            </Notice>
          )}
          {data.programs.map((program) => (
            <ProgramReport key={program.program_id} program={program} />
          ))}
          {data.unused.length > 0 && (
            <section aria-labelledby="unused-title">
              <h2 id="unused-title">Credit no requirement uses</h2>
              <p>
                These courses earned credit but do not count toward any requirement of your
                programs.
              </p>
              <ul className="applied">
                {data.unused.map((use) => (
                  <li key={use.record_id}>
                    <CourseCode code={use.code} /> {hoursText(use.hours)}
                    {use.in_progress && ", in progress"}
                  </li>
                ))}
              </ul>
            </section>
          )}
          <div className="next-step">
            <button type="button" className="button primary" onClick={() => go("graph")}>
              Next: see which courses open up others
            </button>
            <button type="button" className="button" onClick={() => window.print()}>
              Print this audit
            </button>
          </div>
        </div>
      )}
    </>
  );
}
