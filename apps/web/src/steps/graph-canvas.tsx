"use client";

import "@xyflow/react/dist/base.css";

import {
  Controls, Handle, MarkerType, Position, ReactFlow, useReactFlow, type Edge, type Node, type NodeProps,
  type ReactFlowInstance,
} from "@xyflow/react";
import { useEffect, useMemo, useRef, type FocusEvent, type KeyboardEvent } from "react";

import type { GraphNode, PrereqGraph } from "../api/types";
import { chainOf, GRAPH_STATUS, layout, NODE_HEIGHT, NODE_WIDTH } from "../domain/graph";
import { Icon } from "../ui/icons";

type CourseNode = Node<{ course: GraphNode }, "course">;

function CourseBox({ data: { course } }: NodeProps<CourseNode>) {
  const { icon, label } = GRAPH_STATUS[course.status];
  // A rule with a course outside this graph, or with text only, has no line. Say that it exists.
  const hidden = course.groups.filter((group) => !group.drawn).length;
  return (
    <>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <span className="node-code"><Icon name={icon} />{course.code}</span>
      <span className="node-title">{course.title}</span>
      <span className="node-status">
        {label}{course.required && " · Required"}
        {hidden > 0 && ` · +${hidden} ${hidden === 1 ? "rule" : "rules"}`}
      </span>
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </>
  );
}

const nodeTypes = { course: CourseBox };

/**
 * Large enough to read. The whole degree does not fit at this size, so "fit view" is one click.
 * The left margin keeps the first column clear of the zoom buttons.
 */
const READABLE = { x: 72, y: 16, zoom: 0.85 };

/** Room beside a course in focus: the zoom buttons on the left, its outline on the right. */
const FOCUS_ROOM = { left: 68, right: 12 };

/** Bring the selected course into the middle, also when it was picked from the details. */
function FollowSelection({ at }: { at: { x: number; y: number } | undefined }) {
  const { setCenter } = useReactFlow();
  useEffect(() => {
    if (!at) return;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    void setCenter(at.x + NODE_WIDTH / 2, at.y + NODE_HEIGHT / 2, {
      zoom: READABLE.zoom, duration: still ? 0 : 250,
    });
  }, [at, setCenter]);
  return null;
}

export default function GraphCanvas({ graph, courses, selected, onSelect }: {
  graph: PrereqGraph;
  courses: readonly GraphNode[];
  selected: string | null;
  onSelect: (code: string | null) => void;
}) {
  const positions = useMemo(() => layout(courses, graph.edges), [courses, graph.edges]);
  const chain = useMemo(
    () => (selected ? chainOf(graph.edges, selected) : null), [graph.edges, selected],
  );

  const nodes = useMemo(() => courses.map((course): CourseNode => ({
    id: course.code,
    type: "course",
    position: positions.get(course.code)!,
    data: { course },
    width: NODE_WIDTH,
    height: NODE_HEIGHT,
    selected: course.code === selected,
    className: `node-${course.status}${chain && !chain.has(course.code) ? " dimmed" : ""}`,
    ariaRole: "button",
    domAttributes: { "aria-pressed": course.code === selected },
  })), [courses, positions, selected, chain]);

  const edges = useMemo(() => {
    const alternatives = new Map<string, number>();
    const key = (edge: PrereqGraph["edges"][number]) => `${edge.target}/${edge.group}`;
    for (const edge of graph.edges) {
      alternatives.set(key(edge), (alternatives.get(key(edge)) ?? 0) + 1);
    }
    return graph.edges
      .filter((edge) => positions.has(edge.source) && positions.has(edge.target))
      .map((edge): Edge => {
        const near = edge.source === selected || edge.target === selected;
        const either = alternatives.get(key(edge))! > 1;
        // Short, to fit between two columns. The line style shows the rest.
        const label = [
          edge.kind === "corequisite" && "Corequisite",
          edge.min_grade && `${edge.min_grade} or better`,
          edge.concurrent && edge.kind === "prerequisite" && "same term",
        ].filter(Boolean).join(", ");
        return {
          id: `${edge.kind}/${edge.group}/${edge.source}/${edge.target}`,
          source: edge.source,
          target: edge.target,
          className: [
            either ? "edge-either"
              : edge.kind === "corequisite" || edge.concurrent ? "edge-same-term" : "",
            chain && !(chain.has(edge.source) && chain.has(edge.target)) ? "dimmed" : "",
            near ? "edge-near" : "",
          ].filter(Boolean).join(" "),
          // Labels on every line would hide the picture. The table and details have them all.
          label: near ? label || undefined : undefined,
          markerEnd: { type: MarkerType.ArrowClosed, color: "context-stroke" },
        };
      });
  }, [graph.edges, positions, selected, chain]);

  const press = (event: KeyboardEvent) => {
    const node = (event.target as Element).closest<HTMLElement>(".react-flow__node");
    if (node && (event.key === "Enter" || event.key === " ")) {
      event.preventDefault();
      onSelect(node.dataset.id === selected ? null : node.dataset.id!);
    }
  };

  // Whoever tabs through the courses must see the one in focus, clear of the zoom buttons.
  const flow = useRef<ReactFlowInstance<CourseNode> | null>(null);
  const follow = (event: FocusEvent<HTMLElement>) => {
    const code = event.target.matches(".react-flow__node:focus-visible") && event.target.dataset.id;
    const at = code ? positions.get(code) : undefined;
    if (!at || !flow.current) return;
    // On a phone, a course at the largest zoom is wider than the drawing.
    const { clientWidth, clientHeight } = event.currentTarget;
    const free = clientWidth - FOCUS_ROOM.left - FOCUS_ROOM.right;
    const zoom = Math.min(flow.current.getZoom(), free / NODE_WIDTH);
    void flow.current.setViewport({
      x: FOCUS_ROOM.left + free / 2 - (at.x + NODE_WIDTH / 2) * zoom,
      y: clientHeight / 2 - (at.y + NODE_HEIGHT / 2) * zoom,
      zoom,
    });
    event.currentTarget.scrollIntoView({ block: "nearest" });
  };

  return (
    <div className="graph-canvas" onKeyDown={press} onFocus={follow}>
      <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes}
        aria-label="Prerequisite graph"
        defaultViewport={READABLE} minZoom={0.1} maxZoom={1.5}
        nodesDraggable={false} nodesConnectable={false} edgesFocusable={false}
        deleteKeyCode={null} selectionKeyCode={null} multiSelectionKeyCode={null}
        zoomOnScroll={false} preventScrolling={false} autoPanOnNodeFocus={false}
        onInit={(instance) => { flow.current = instance; }}
        onNodeClick={(_event, node) => onSelect(node.id === selected ? null : node.id)}
        onPaneClick={() => onSelect(null)}
        ariaLabelConfig={{
          "node.a11yDescription.default": "Press Enter to see this course and highlight its chain.",
          "node.a11yDescription.keyboardDisabled":
            "Press Enter to see this course and highlight its chain.",
          "controls.ariaLabel": "Zoom",
        }}>
        <FollowSelection at={selected ? positions.get(selected) : undefined} />
        <Controls showInteractive={false} fitViewOptions={{ padding: 0.05, duration: 0 }} />
      </ReactFlow>
    </div>
  );
}
