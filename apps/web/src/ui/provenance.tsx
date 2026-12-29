import type { ProgramAudit } from "../api/types";
import { Disclosure, External } from "./parts";

const KINDS = {
  bulletin: "Bulletin",
  major_map: "Major map",
  department_page: "Department page",
  regulation: "Academic regulations",
} as const;

export function CatalogDate({ value }: { value: string }) {
  return (
    <time dateTime={value.slice(0, 10)}>
      {new Date(value).toLocaleDateString("en-US", {
        year: "numeric", month: "long", day: "numeric", timeZone: "UTC",
      })}
    </time>
  );
}

function pageName(url: string): string {
  const parts = new URL(url).pathname.split("/").filter(Boolean);
  return (parts.at(-1) ?? url).replace(/\.\w+$/, "").replaceAll(/[-_]+/g, " ");
}

export function Sources({ sources }: { sources: ProgramAudit["sources"] }) {
  // Several rules can cite one page at different times. One link per page is enough.
  const pages = [...new Map(sources.map((source) => [source.url, source])).values()];
  return (
    <Disclosure summary={`Official sources (${pages.length})`}>
      <ul className="sources">
        {pages.map((source) => (
          <li key={source.id}>
            <External href={source.url}>{KINDS[source.kind]}: {pageName(source.url)}</External>
            <span className="muted"> read <CatalogDate value={source.retrieved_at} /></span>
          </li>
        ))}
      </ul>
    </Disclosure>
  );
}
