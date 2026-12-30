import type { GraphEdge, GraphGroup, GraphNode, PrereqGraph } from "../api/types";
import type { StatusLook } from "./audit";

export type GraphStatus = GraphNode["status"];

export const GRAPH_STATUS: Record<GraphStatus, StatusLook> = {
  complete: { label: "Completed", tone: "ok", icon: "check" },
  in_progress: { label: "In progress", tone: "progress", icon: "clock" },
  available: { label: "Eligible next", tone: "accent", icon: "arrow" },
  conditional: {
    label: "Eligible if you pass current courses", tone: "progress", icon: "hourglass",
  },
  locked: { label: "Blocked", tone: "plain", icon: "lock" },
  needs_review: { label: "Needs advisor review", tone: "review", icon: "advisor" },
};

export const GROUP_STATUS: Record<GraphGroup["status"], StatusLook> = {
  confirmed: { label: "Met", tone: "ok", icon: "check" },
  conditional: { label: "Met if you pass current courses", tone: "progress", icon: "hourglass" },
  unresolved: { label: "Ask your advisor", tone: "review", icon: "advisor" },
  unmet: { label: "Not met", tone: "plain", icon: "open" },
};

export interface GraphFilter {
  query: string;
  status: GraphStatus | "all";
  requiredOnly: boolean;
  programId: string | "all";
}

export const NO_FILTER: GraphFilter = {
  query: "", status: "all", requiredOnly: false, programId: "all",
};

/** The one filter both views use, so the picture and the table always hold the same courses. */
export function filterNodes(nodes: readonly GraphNode[], filter: GraphFilter): GraphNode[] {
  const words = filter.query.toLowerCase().split(/\s+/).filter(Boolean);
  return nodes
    .filter((node) => {
      const text = [node.code, node.code.replace(" ", ""), node.title, ...node.aliases]
        .join(" ").toLowerCase();
      return (filter.status === "all" || node.status === filter.status) &&
        (!filter.requiredOnly || node.required) &&
        (filter.programId === "all" || node.program_ids.includes(filter.programId)) &&
        words.every((word) => text.includes(word));
    })
    .toSorted((a, b) => a.depth - b.depth || a.code.localeCompare(b.code));
}

/** Courses that name this one in a prerequisite. */
export function unlocks(graph: PrereqGraph, code: string): string[] {
  const targets = graph.edges
    .filter((edge) => edge.source === code && edge.kind === "prerequisite")
    .map((edge) => edge.target);
  return [...new Set(targets)].toSorted();
}

/** The course, everything that leads to it, and everything it leads to. */
export function chainOf(edges: readonly GraphEdge[], code: string): Set<string> {
  const chain = new Set([code]);
  const walk = (from: "source" | "target", to: "source" | "target") => {
    const seen = new Set([code]);
    const queue = [code];
    for (let next = queue.pop(); next !== undefined; next = queue.pop()) {
      for (const edge of edges) {
        if (edge[from] === next && !seen.has(edge[to])) {
          seen.add(edge[to]);
          chain.add(edge[to]);
          queue.push(edge[to]);
        }
      }
    }
  };
  walk("target", "source");
  walk("source", "target");
  return chain;
}

export const NODE_WIDTH = 208;
export const NODE_HEIGHT = 76;
const COLUMN_GAP = 104;
const ROW_GAP = 16;
const LOOSE_COLUMNS = 5;

export type Position = { x: number; y: number };

/**
 * One column per depth, which the API already worked out. Each pass moves a course towards the
 * average height of its neighbours, so lines cross less. Courses with no lines go in a block
 * below. The same graph always gives the same picture.
 */
export function layout(
  nodes: readonly GraphNode[], edges: readonly GraphEdge[],
): Map<string, Position> {
  const shown = new Set(nodes.map((node) => node.code));
  const neighbours = new Map<string, string[]>();
  for (const { source, target } of edges) {
    if (!shown.has(source) || !shown.has(target)) continue;
    neighbours.set(source, [...(neighbours.get(source) ?? []), target]);
    neighbours.set(target, [...(neighbours.get(target) ?? []), source]);
  }
  const linked = nodes.filter((node) => neighbours.has(node.code));
  const loose = nodes.filter((node) => !neighbours.has(node.code));
  const depths = [...new Set(linked.map((node) => node.depth))].toSorted((a, b) => a - b);
  const columns = depths.map((depth) =>
    linked.filter((node) => node.depth === depth).map((node) => node.code).toSorted());

  const height = new Map<string, number>();
  const place = (column: readonly string[]) => column.forEach((code, row) =>
    height.set(code, row - (column.length - 1) / 2));
  columns.forEach(place);
  for (let pass = 0; pass < 6; pass += 1) {
    for (const column of pass % 2 ? columns.toReversed() : columns) {
      const pull = new Map(column.map((code) => {
        const heights = neighbours.get(code)!.map((other) => height.get(other)!);
        return [code, heights.reduce((sum, value) => sum + value, 0) / heights.length];
      }));
      column.sort((a, b) => pull.get(a)! - pull.get(b)! || a.localeCompare(b));
      place(column);
    }
  }

  const row = NODE_HEIGHT + ROW_GAP;
  const tallest = Math.max(0, ...columns.map((column) => column.length));
  const positions = new Map<string, Position>();
  columns.forEach((column, index) => column.forEach((code) => positions.set(code, {
    x: index * (NODE_WIDTH + COLUMN_GAP),
    y: (height.get(code)! + (tallest - 1) / 2) * row,
  })));
  const top = tallest ? tallest * row + row / 2 : 0;
  loose.forEach((node, index) => positions.set(node.code, {
    x: (index % LOOSE_COLUMNS) * (NODE_WIDTH + ROW_GAP),
    y: top + Math.floor(index / LOOSE_COLUMNS) * row,
  }));
  return positions;
}
