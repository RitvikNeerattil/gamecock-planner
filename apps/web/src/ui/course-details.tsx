"use client";

import { useEffect, useRef, type ReactNode } from "react";

import { getCourse } from "../api/client";
import type { CourseDetail, PrereqExpr } from "../api/types";
import { useRequest } from "../api/use-request";
import { formatHours } from "../domain/courses";
import { describeLeaf, isGroup } from "../domain/prerequisites";
import { usePlanner } from "../planner-context";
import { External, Notice } from "./parts";
import { CatalogDate } from "./provenance";

const CATALOG_CODE = /^[A-Z]{4} [A-Z]?\d{3}[A-Z]{0,2}$/;

/** A course code that opens its details. Codes no catalog can hold stay plain text. */
export function CourseCode({ code }: { code: string }) {
  const { showCourse } = usePlanner();
  if (!CATALOG_CODE.test(code)) return <span className="code">{code}</span>;
  return (
    <button type="button" className="link code" onClick={() => showCourse(code)}>{code}</button>
  );
}

function Prerequisites({ expr }: { expr: PrereqExpr }) {
  if (!isGroup(expr)) return <>{describeLeaf(expr)}</>;
  if (expr.items.length === 1) return <Prerequisites expr={expr.items[0]!} />;
  return (
    <>
      {expr.op === "all" ? "All of these:" : "One of these:"}
      <ul className="explained">
        {expr.items.map((item, index) => <li key={index}><Prerequisites expr={item} /></li>)}
      </ul>
    </>
  );
}

function hoursRange({ min, max }: CourseDetail["hours"]): string {
  return min === max ? formatHours(min) : `${formatHours(min)} to ${formatHours(max)}`;
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return <div><dt>{name}</dt><dd>{children}</dd></div>;
}

/** The printed rules, from the course's own tree: "A and B, or C" stays readable that way. */
export function CourseFacts({ code }: { code: string }) {
  const { catalog } = usePlanner();
  const { year } = catalog;
  const { data, error, retry } = useRequest(
    year && `${year}/${code}`, (signal) => getCourse(code, year!, signal),
  );
  if (error) {
    return (
      <Notice tone="plain" icon="info" alert>
        <p>
          {error.code === "unknown-course"
            ? `${code} is not in the ${year} catalog.`
            : "We could not load this course."}
        </p>
        {error.code !== "unknown-course" && (
          <button type="button" className="button" onClick={retry}>Try again</button>
        )}
      </Notice>
    );
  }
  if (!data || data.code !== code) return <p className="working">Loading course details…</p>;
  return (
    <>
      <dl className="facts">
        <Fact name="Title">{data.title}</Fact>
        <Fact name="Credit hours">{hoursRange(data.hours)}</Fact>
        <Fact name="Prerequisites">
          {data.prerequisites ? <Prerequisites expr={data.prerequisites} /> : "None printed"}
        </Fact>
        {data.corequisites && (
          <Fact name="Corequisites"><Prerequisites expr={data.corequisites} /></Fact>
        )}
        <Fact name="Offered">
          {data.seasons.length
            ? data.seasons.map((season) => season[0]!.toUpperCase() + season.slice(1)).join(", ")
            : "Not stated, so check the class schedule"}
        </Fact>
        {data.cross_listed.length > 0 && (
          <Fact name="Same course as">{data.cross_listed.join(", ")}</Fact>
        )}
        {data.mutually_exclusive_with.length > 0 && (
          <Fact name="No credit with">{data.mutually_exclusive_with.join(", ")}</Fact>
        )}
        {data.core.length > 0 && (
          <Fact name="Carolina Core">{data.core.map((credit) => credit.outcome).join(", ")}</Fact>
        )}
      </dl>
      {data.unparsed.length > 0 && (
        <Notice tone="review" icon="advisor" title="Ask your advisor">
          <p>We could not check this part of the rule: {data.unparsed.join("; ")}</p>
        </Notice>
      )}
      <p>
        <External href={data.url}>Official course description</External>{" "}
        <span className="muted">Data from <CatalogDate value={data.updated_at} /></span>
      </p>
    </>
  );
}

export function CourseDialog({ code, onClose }: { code: string; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  return (
    <dialog ref={dialog} className="dialog" aria-labelledby="course-title" onClose={onClose}>
      <h2 id="course-title" className="code">{code}</h2>
      <CourseFacts code={code} />
      <div className="actions">
        <button type="button" className="button" onClick={() => dialog.current?.close()}>
          Close
        </button>
      </div>
    </dialog>
  );
}
