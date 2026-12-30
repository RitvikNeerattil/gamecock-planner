"use client";

import dynamic from "next/dynamic";
import {
  Component, useEffect, useId, useMemo, useRef, useState, type ReactNode,
} from "react";

import { buildGraph } from "../api/client";
import type { GraphNode, PrereqGraph } from "../api/types";
import { useRequest } from "../api/use-request";
import { formatHours } from "../domain/courses";
import {
  filterNodes, GRAPH_STATUS, GROUP_STATUS, NO_FILTER, unlocks, type GraphFilter, type GraphStatus,
} from "../domain/graph";
import { usePlanner } from "../planner-context";
import { CourseFacts } from "../ui/course-details";
import { Badge, Disclosure, Notice } from "../ui/parts";
import { CatalogDate } from "../ui/provenance";

// Browser only. React Flow sets inline styles, which our CSP blocks in HTML from the server.
const GraphCanvas = dynamic(() => import("./graph-canvas"), {
  ssr: false,
  loading: () => <p className="working">Drawing the graph…</p>,
});

class CanvasBoundary extends Component<{ onFail: () => void; children: ReactNode }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch() {
    this.props.onFail();
  }
  render() {
    return this.state.failed ? null : this.props.children;
  }
}

function hours(node: GraphNode): string {
  if (!node.hours) return "Not known";
  const { min, max } = node.hours;
  return min === max ? formatHours(min) : `${formatHours(min)}–${formatHours(max)}`;
}

function Status({ status }: { status: GraphStatus }) {
  const { tone, icon, label } = GRAPH_STATUS[status];
  return <Badge tone={tone} icon={icon}>{label}</Badge>;
}

function Conditions({ node }: { node: GraphNode }) {
  if (!node.groups.length) return <>None printed</>;
  return (
    <ul className="conditions">
      {node.groups.map((group) => {
        const { tone, icon, label } = GROUP_STATUS[group.status];
        return (
          <li key={group.id}>
            {group.kind === "corequisite" && "Corequisite: "}{group.text}{" "}
            <Badge tone={tone} icon={icon}>{label}</Badge>
          </li>
        );
      })}
    </ul>
  );
}

const COLUMNS = ["Course", "Hours", "Status", "Requirement", "Needs first", "Opens up"];

/** The table states its roles, because on phones the stylesheet turns rows into blocks. */
function CourseTable({ graph, courses, selected, onSelect }: {
  graph: PrereqGraph; courses: readonly GraphNode[]; selected: string | null;
  onSelect: (code: string) => void;
}) {
  return (
    <table className="graph-table" role="table">
      <caption className="sr-only">
        Courses in your programs, with what each one needs first and what it opens up
      </caption>
      <thead role="rowgroup">
        <tr role="row">
          {COLUMNS.map((name) => <th key={name} scope="col" role="columnheader">{name}</th>)}
        </tr>
      </thead>
      <tbody role="rowgroup">
        {courses.map((node) => {
          const next = unlocks(graph, node.code);
          return (
            <tr key={node.code} role="row"
              className={node.code === selected ? "selected" : undefined}>
              <th scope="row" role="rowheader">
                <button type="button" className="link code" aria-pressed={node.code === selected}
                  onClick={() => onSelect(node.code)}>
                  {node.code}
                </button>
                <span className="course-title">{node.title}</span>
                {node.aliases.length > 0 && (
                  <span className="muted">Same as {node.aliases.join(", ")}</span>
                )}
              </th>
              <td role="cell" data-label="Hours">{hours(node)}</td>
              <td role="cell" data-label="Status"><Status status={node.status} /></td>
              <td role="cell" data-label="Requirement">{node.required ? "Required" : "Not required by name"}</td>
              <td role="cell" data-label="Needs first">
                <Conditions node={node} />
                {node.notes.map((note) => <p key={note} className="muted">{note}</p>)}
              </td>
              <td role="cell" data-label="Opens up">{next.join(", ") || "Nothing here"}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function Details({ graph, node, onSelect, onClose }: {
  graph: PrereqGraph; node: GraphNode; onSelect: (code: string) => void; onClose: () => void;
}) {
  const next = unlocks(graph, node.code);
  return (
    <aside className="details" aria-labelledby="details-title">
      <h2 id="details-title" tabIndex={-1}><span className="code">{node.code}</span></h2>
      <div className="badges">
        <Status status={node.status} />
        <Badge tone="plain" icon="choice">{node.required ? "Required" : "Not required by name"}</Badge>
      </div>
      {node.notes.length > 0 && (
        <Notice tone="review" icon="advisor">
          {node.notes.map((note) => <p key={note}>{note}</p>)}
        </Notice>
      )}
      <h3>What it needs, checked against your courses</h3>
      <Conditions node={node} />
      <h3>What it opens up</h3>
      {next.length ? (
        <ul className="jump-list">
          {next.map((code) => (
            <li key={code}>
              <button type="button" className="link code" onClick={() => onSelect(code)}>
                {code}
              </button>
            </li>
          ))}
        </ul>
      ) : <p>No course here needs it.</p>}
      <h3>As printed in the catalog</h3>
      <CourseFacts key={node.code} code={node.code} />
      <button type="button" className="button" onClick={onClose}>Close details</button>
    </aside>
  );
}

function Filters({ filter, onChange, nodes }: {
  filter: GraphFilter; onChange: (filter: GraphFilter) => void; nodes: readonly GraphNode[];
}) {
  const { session, catalog } = usePlanner();
  const id = useId();
  return (
    <div className="filters">
      <div className="field">
        <label htmlFor={`${id}-query`}>Find a course</label>
        <input id={`${id}-query`} type="search" value={filter.query} autoComplete="off"
          maxLength={100}
          onChange={(event) => onChange({ ...filter, query: event.target.value })} />
      </div>
      <div className="field">
        <label htmlFor={`${id}-status`}>Status</label>
        <select id={`${id}-status`} value={filter.status}
          onChange={(event) =>
            onChange({ ...filter, status: event.target.value as GraphFilter["status"] })}>
          <option value="all">All ({nodes.length})</option>
          {Object.entries(GRAPH_STATUS).map(([status, { label }]) => (
            <option key={status} value={status}>
              {label} ({nodes.filter((node) => node.status === status).length})
            </option>
          ))}
        </select>
      </div>
      {session.programIds.length > 1 && (
        <div className="field">
          <label htmlFor={`${id}-program`}>Program</label>
          <select id={`${id}-program`} value={filter.programId}
            onChange={(event) => onChange({ ...filter, programId: event.target.value })}>
            <option value="all">All programs</option>
            {session.programIds.map((program) => (
              <option key={program} value={program}>
                {catalog.programs?.find((entry) => entry.id === program)?.title ?? program}
              </option>
            ))}
          </select>
        </div>
      )}
      <label className="check">
        <input type="checkbox" checked={filter.requiredOnly}
          onChange={(event) => onChange({ ...filter, requiredOnly: event.target.checked })} />
        <span>Required courses only</span>
      </label>
    </div>
  );
}

export function GraphStep() {
  const { session, catalog, go, announce } = usePlanner();
  const { year, programIds, records, attested, choices } = session;
  const updated = catalog.meta?.years.find((entry) => entry.year === year)?.updated_at;
  const request = year && programIds.length
    ? { year, program_ids: programIds, records, attested, choices } : null;
  const { data: graph, error, loading, retry } = useRequest(
    request && JSON.stringify(request),
    (signal) => buildGraph(request!, signal),
  );
  // Small screens start with the table: panning a wide drawing there is hard work.
  const [view, setView] = useState<"graph" | "table">(() =>
    window.matchMedia("(min-width: 48rem)").matches ? "graph" : "table");
  const [failed, setFailed] = useState(false);
  const [filter, setFilter] = useState(NO_FILTER);
  const [selected, setSelected] = useState<string | null>(null);
  const opener = useRef<string>(undefined);

  const courses = useMemo(
    () => (graph ? filterNodes(graph.nodes, filter) : []), [graph, filter],
  );
  const node = graph?.nodes.find((entry) => entry.code === selected);

  useEffect(() => {
    if (graph) announce(`Prerequisite graph ready with ${graph.nodes.length} courses.`);
  }, [graph, announce]);

  useEffect(() => {
    if (selected) document.getElementById("details-title")?.focus();
  }, [selected]);

  if (!request) {
    return (
      <>
        <h1 id="step-title" tabIndex={-1}>Prerequisite graph</h1>
        <p className="lede">Choose at least one program, and its courses appear here.</p>
        <button type="button" className="button primary" onClick={() => go("programs")}>
          Choose your programs
        </button>
      </>
    );
  }

  const select = (code: string | null) => {
    if (code && !selected) opener.current = code;
    setSelected(code);
  };
  const close = () => {
    setSelected(null);
    const code = opener.current;
    const target = [...document.querySelectorAll<HTMLElement>(
      ".graph-table button, .react-flow__node",
    )].find((element) => element.dataset.id === code || element.textContent === code);
    // The filters may have hidden the course that opened the details.
    (target ?? document.getElementById("step-title"))?.focus();
  };

  return (
    <>
      <h1 id="step-title" tabIndex={-1}>Prerequisite graph</h1>
      <p className="lede">
        See which courses you can take next and what each one opens up. Select a course for its
        details. The graph and the table hold the same courses.
      </p>
      {error && (
        <Notice tone="error" icon="warning" title="We could not build the graph" alert>
          <p>{error.message}</p>
          <div className="actions">
            <button type="button" className="button" onClick={retry}>Try again</button>
            <button type="button" className="button" onClick={() => go("audit")}>
              Back to the audit
            </button>
          </div>
        </Notice>
      )}
      {loading && <p className="working">{graph ? "Updating the graph…" : "Building the graph…"}</p>}
      {graph && !error && (
        <>
          <Filters filter={filter} onChange={setFilter} nodes={graph.nodes} />
          <div className="view-bar">
            <div className="segments" role="group" aria-label="View">
              <button type="button" className="button" aria-pressed={view === "graph"}
                onClick={() => {
                  setFailed(false);
                  setView("graph");
                }}>
                Graph
              </button>
              <button type="button" className="button" aria-pressed={view === "table"}
                onClick={() => setView("table")}>
                Table
              </button>
            </div>
            <p role="status" className="muted">
              Showing {courses.length} of {graph.nodes.length} courses
            </p>
          </div>
          {failed && (
            <Notice tone="plain" icon="info">
              <p>The drawing did not work in this browser, so here is the table instead.</p>
            </Notice>
          )}
          <div className={node || view === "graph" ? "graph-area with-details" : "graph-area"} aria-busy={loading}>
            <div>
              {courses.length === 0 ? (
                <p>
                  No course matches these filters.{" "}
                  <button type="button" className="link" onClick={() => setFilter(NO_FILTER)}>
                    Clear the filters
                  </button>
                </p>
              ) : view === "graph" ? (
                <>
                  <CanvasBoundary onFail={() => {
                    setFailed(true);
                    setView("table");
                  }}>
                    <GraphCanvas key={JSON.stringify(filter)} graph={graph} courses={courses}
                      selected={selected} onSelect={select} />
                  </CanvasBoundary>
                  <ul className="legend" aria-label="Lines in the graph">
                    <li><i className="line" aria-hidden="true" />Needed first</li>
                    <li><i className="line line-either" aria-hidden="true" />One of several is enough</li>
                    <li><i className="line line-same-term" aria-hidden="true" />Same term is fine</li>
                    <li>“+1 rule” marks a rule without a line, shown in the course details</li>
                  </ul>
                </>
              ) : (
                <CourseTable graph={graph} courses={courses} selected={selected}
                  onSelect={select} />
              )}
            </div>
            {node ? (
              <Details graph={graph} node={node} onSelect={select} onClose={close} />
            ) : view === "graph" && (
              // Holds the column open, so the drawing does not jump when a course is selected.
              <p className="details-empty muted">
                Select a course to see what it needs, what it opens up and its printed rules.
              </p>
            )}
          </div>
          {graph.lists.length > 0 && (
            <section aria-labelledby="lists-title" className="choice-lists">
              <h2 id="lists-title">Choices from long lists</h2>
              <p>These requirements accept too many courses to draw or list above.</p>
              <ul>
                {graph.lists.map((list) => (
                  <li key={`${list.program_id}/${list.node_id}`}>
                    <h3>{list.label}</h3>
                    <p>{list.rule}{!list.required && " (optional)"}</p>
                    <Disclosure summary={
                      list.courses.length < list.course_count
                        ? `First ${list.courses.length} of ${list.course_count} courses`
                        : `${list.course_count} courses`
                    }>
                      <p className="code-list">{list.courses.join(", ")}</p>
                    </Disclosure>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
      <Notice tone="review" icon="advisor" title="Verify with your advisor">
        <p>
          Prerequisites come from the current bulletin and can change. Check the official course
          page before you register.
          {updated && <> Catalog data for {year}, last updated <CatalogDate value={updated} />.</>}
        </p>
      </Notice>
      <div className="next-step">
        <button type="button" className="button primary" onClick={() => go("plan")}>
          Next: plan your semesters
        </button>
      </div>
    </>
  );
}
