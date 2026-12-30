"use client";

import "@xyflow/react/dist/base.css";

import {
  Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps,
} from "@xyflow/react";
import { useMemo, type KeyboardEvent } from "react";

import type { GraphNode, PrereqGraph } from "../api/types";
import { chainOf, GRAPH_STATUS, layout, NODE_HEIGHT, NODE_WIDTH } from "../domain/graph";
import { Icon } from "../ui/icons";

type CourseNode = Node<{ course: GraphNode }, "course">;

function CourseBox({ data: { course } }: NodeProps<CourseNode>) {
  const { icon, label } = GRAPH_STATUS[course.status];
  return (
    <>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <span className="node-code"><Icon name={icon} />{course.code}</span>
      <span className="node-title">{course.title}</span>
      <span className="node-status">{label}{course.required && " · Required"}</span>
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </>
  );
}

const nodeTypes = { course: CourseBox };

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
    ariaLabel: `${course.code}, ${course.title}, ${GRAPH_STATUS[course.status].label}` +
      `${course.required ? ", required" : ""}`,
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
        const label = [
          edge.kind === "corequisite" && "Corequisite",
          either && "one of several",
          edge.min_grade && `${edge.min_grade} or better`,
          edge.concurrent && edge.kind === "prerequisite" && "same term allowed",
        ].filter(Boolean).join(", ");
        return {
          id: `${edge.kind}/${edge.group}/${edge.source}/${edge.target}`,
          source: edge.source,
          target: edge.target,
          className: [
            edge.kind === "corequisite" ? "edge-coreq" : either ? "edge-either" : "",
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

  return (
    <div className="graph-canvas" onKeyDown={press}>
      <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes}
        aria-label="Prerequisite graph"
        fitView fitViewOptions={{ padding: 0.05, minZoom: 0.45, duration: 0 }} minZoom={0.1} maxZoom={1.5}
        nodesDraggable={false} nodesConnectable={false} edgesFocusable={false}
        deleteKeyCode={null} selectionKeyCode={null} multiSelectionKeyCode={null}
        zoomOnScroll={false} preventScrolling={false}
        onNodeClick={(_event, node) => onSelect(node.id === selected ? null : node.id)}
        onPaneClick={() => onSelect(null)}
        ariaLabelConfig={{
          "node.a11yDescription.default": "Press Enter to see this course and highlight its chain.",
          "node.a11yDescription.keyboardDisabled":
            "Press Enter to see this course and highlight its chain.",
          "controls.ariaLabel": "Zoom",
        }}>
        <Controls showInteractive={false} fitViewOptions={{ padding: 0.05, duration: 0 }} />
      </ReactFlow>
    </div>
  );
}
