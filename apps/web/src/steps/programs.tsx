"use client";

import { useId, useState } from "react";

import type { ProgramSummary } from "../api/types";
import { conflicts, searchPrograms } from "../domain/programs";
import { usePlanner } from "../planner-context";
import { MAX_PROGRAMS } from "../session/state";
import { Disclosure, External, Notice } from "../ui/parts";
import { CatalogDate } from "../ui/provenance";
import { TrustBadge } from "../ui/trust";

const KINDS = [["all", "All"], ["major", "Majors"], ["minor", "Minors"]] as const;
const KIND_LABELS = { major: "Major", minor: "Minor", certificate: "Certificate" } as const;

function names(programs: readonly ProgramSummary[]): string {
  return programs.map((program) => program.title).join(" or ");
}

function Choice({ program, all }: { program: ProgramSummary; all: readonly ProgramSummary[] }) {
  const { session, catalog, dispatch } = usePlanner();
  const note = useId();
  const chosen = session.programIds.includes(program.id);
  const clash = conflicts(program, all.filter((other) => session.programIds.includes(other.id)));
  const full = session.programIds.length >= MAX_PROGRAMS;
  const blocked = chosen ? null
    : clash.length ? `Remove a program first. This one cannot be combined with: ${names(clash)}`
      : full ? `You can choose up to ${MAX_PROGRAMS} programs.` : null;
  const never = conflicts(program, all);
  return (
    <li className="program-choice">
      <label className="check">
        {/* Not `disabled`: keyboard users must be able to reach it and hear why it is blocked. */}
        <input type="checkbox" checked={chosen} aria-disabled={blocked ? true : undefined}
          aria-describedby={note}
          onChange={() => {
            if (!blocked && catalog.year) {
              dispatch({ type: "program-toggled", id: program.id, year: catalog.year });
            }
          }} />
        <span className="program-name">{program.title}</span>
      </label>
      <div id={note} className="program-note">
        <p className="muted">{KIND_LABELS[program.kind]}, {program.college}</p>
        <TrustBadge trust={program.trust} />
        {blocked
          ? <p className="field-error">{blocked}</p>
          : never.length > 0 && (
            <p className="muted">Cannot be combined with: {names(never)}</p>
          )}
      </div>
    </li>
  );
}

function Unavailable({ programs }: { programs: readonly ProgramSummary[] }) {
  return (
    <ul className="unavailable">
      {programs.map((program) => (
        <li key={program.id}>
          <span className="program-name">{program.title}</span>
          <TrustBadge trust={program.trust} />
          <External href={program.bulletin_url}>
            Bulletin page{" "}<span className="sr-only">for {program.title}</span>
          </External>
        </li>
      ))}
    </ul>
  );
}

export function ProgramsStep() {
  const { session, catalog, dispatch, go, confirm } = usePlanner();
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<(typeof KINDS)[number][0]>("all");
  const year = useId();
  const search = useId();
  const { meta, programs = [] } = catalog;
  const info = meta?.years.find((entry) => entry.year === catalog.year);
  const latest = meta?.catalog_years.toSorted().at(-1);
  const older = Boolean(catalog.year && latest && catalog.year < latest);
  const found = searchPrograms(programs, query, kind);
  const ready = found.filter((program) => program.trust !== "not_yet");
  const missing = found.filter((program) => program.trust === "not_yet");
  const chosen = session.programIds.map((id) => ({
    id, title: programs.find((program) => program.id === id)?.title,
  }));

  const chooseYear = async (next: string) => {
    if (session.programIds.length && !(await confirm({
      title: `Change to ${next}?`,
      body: "Requirements differ from year to year, so this clears your programs, answers and picked options. Your courses stay.",
      action: "Change the year",
      cancel: "Keep this year",
    }))) return;
    dispatch({ type: "year-chosen", year: next });
  };

  return (
    <>
      <h1 id="step-title" tabIndex={-1}>Choose your programs</h1>
      <p className="lede">
        Pick your catalog year, then every major and minor you want to check. You can also try
        out programs you are only thinking about.
      </p>
      {catalog.error && (
        <Notice tone="error" icon="warning" title="We could not load the programs" alert>
          <p>The catalog is not available right now. Your courses are still here.</p>
          <button type="button" className="button" onClick={catalog.retry}>Try again</button>
        </Notice>
      )}
      <div className="programs">
        <div>
          <div className="field year-field">
            <label htmlFor={year}>Catalog year</label>
            <select id={year} value={catalog.year ?? ""} disabled={!meta}
              aria-describedby={`${year}-note`}
              onChange={(event) => chooseYear(event.target.value)}>
              {!meta && <option value="">Loading…</option>}
              {meta?.catalog_years.toSorted().toReversed().map((name) => (
                <option key={name}>{name}</option>
              ))}
            </select>
            <p id={`${year}-note`} className="field-hint">
              Usually the year you started. A bulletin is valid for eight years. Prerequisites
              always come from the current bulletin.
            </p>
            {older && (
              <Notice tone="review" icon="warning" title={`${catalog.year} comes from major maps only`}>
                The bulletin of that year is not available to this app. Its majors follow the
                official major maps, which do not print every rule, and minors are missing. Check
                every result with your advisor.
              </Notice>
            )}
          </div>

          <section aria-labelledby="find-title" className="finder">
            <h2 id="find-title">Majors and minors</h2>
            <div className="finder-controls">
              <div className="field">
                <label htmlFor={search}>Search by name or college</label>
                <input id={search} type="search" value={query} autoComplete="off" maxLength={100}
                  onChange={(event) => setQuery(event.target.value)} />
              </div>
              <fieldset>
                <legend className="sr-only">Show</legend>
                <div className="segments">
                  {KINDS.map(([value, label]) => (
                    <label key={value}>
                      <input type="radio" name="program-kind" checked={kind === value}
                        onChange={() => setKind(value)} />
                      <span>{label}</span>
                    </label>
                  ))}
                </div>
              </fieldset>
            </div>
            <p role="status" className="muted">
              {catalog.programs
                ? `${ready.length} you can check, ${missing.length} not available yet`
                : !catalog.error && "Loading programs…"}
            </p>
            {ready.length > 0 && (
              <ul className="program-list">
                {ready.map((program) => (
                  <Choice key={program.id} program={program} all={programs} />
                ))}
              </ul>
            )}
            {missing.length > 0 && (
              <Disclosure key={query ? "open" : "closed"} open={query !== ""}
                summary={`${missing.length} ${missing.length === 1 ? "program" : "programs"} we cannot check yet`}>
                <p>
                  We have not turned the rules of these programs into data yet. Their bulletin
                  pages list the requirements.
                </p>
                <Unavailable programs={missing} />
              </Disclosure>
            )}
            {catalog.programs && found.length === 0 && (
              <p>
                No program matches.{" "}
                <button type="button" className="link" onClick={() => {
                  setQuery("");
                  setKind("all");
                }}>
                  Show all programs
                </button>
              </p>
            )}
          </section>
        </div>

        <aside aria-labelledby="chosen-title" className="chosen">
          <h2 id="chosen-title" tabIndex={-1}>Your programs</h2>
          {chosen.length ? (
            <ul>
              {chosen.map(({ id, title }) => (
                <li key={id}>
                  <span>
                    {title ?? id}
                    {catalog.programs && !title && (
                      <span className="field-error"> is not in this catalog year</span>
                    )}
                  </span>
                  <button type="button" className="button quiet"
                    onClick={() => {
                      dispatch({ type: "program-toggled", id, year: catalog.year! });
                      document.getElementById("chosen-title")?.focus();
                    }}>
                    Remove{" "}<span className="sr-only">{title ?? id}</span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">None yet. Select at least one to run the audit.</p>
          )}
          {chosen.length > 0 && (
            <button type="button" className="button primary" onClick={() => go("audit")}>
              Run the audit
            </button>
          )}
          {info && (
            <p className="muted">
              {info.programs.verified + info.programs.ingested} of{" "}
              {info.programs.verified + info.programs.ingested + info.programs.not_yet} programs
              in {info.year} can be checked. Catalog data last updated{" "}
              <CatalogDate value={info.updated_at} />.
            </p>
          )}
        </aside>
      </div>
    </>
  );
}
