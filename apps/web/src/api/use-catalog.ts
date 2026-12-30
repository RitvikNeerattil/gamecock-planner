"use client";

import type { CatalogState } from "../planner-context";
import { getMeta, listPrograms } from "./client";
import { useRequest } from "./use-request";

export function useCatalog(chosen: string | null): CatalogState {
  const meta = useRequest("meta", getMeta);
  const year = chosen ?? meta.data?.catalog_years.toSorted().at(-1) ?? null;
  const programs = useRequest(year, (signal) => listPrograms(year!, signal));
  return {
    meta: meta.data,
    year,
    // The list of the previous year must not stand in for the new one.
    programs: programs.data?.year === year ? programs.data?.programs : undefined,
    error: meta.error ?? programs.error,
    retry: meta.error ? meta.retry : programs.retry,
  };
}
