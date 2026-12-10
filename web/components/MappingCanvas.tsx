"use client";

import { useMemo } from "react";
import { ReactFlow, Handle, Position, type Edge, type Node, type NodeProps } from "@xyflow/react";
import type { MappingView, SessionState } from "@/lib/api";

export const ROUTE_COLOR = { auto: "var(--auto)", review: "var(--review)", manual: "var(--manual)" } as const;
const ROW = 40;

type SourceData = { label: string; focused: boolean; none: boolean; onPick: () => void };
type FieldData = { label: string; required: boolean; empty: boolean; type: string };

function SourceNode({ data }: NodeProps<Node<SourceData>>) {
  return (
    <div
      className={`rf-node rf-src ${data.focused ? "focused" : ""} ${data.none ? "none" : ""}`}
      onClick={data.onPick}
      title={data.label}
    >
      <span className="rf-label">{data.label}</span>
      <Handle type="source" position={Position.Right} style={{ opacity: 0 }} />
    </div>
  );
}

function FieldNode({ data }: NodeProps<Node<FieldData>>) {
  return (
    <div className={`rf-node rf-fld ${data.empty ? "empty" : ""}`} title={`${data.label} (${data.type})`}>
      <Handle type="target" position={Position.Left} style={{ opacity: 0 }} />
      <span className="rf-label">{data.label}</span>
      {data.required && <span className="req-mark" aria-label="required">*</span>}
    </div>
  );
}

const nodeTypes = { source: SourceNode, field: FieldNode };

function edgeColor(m: MappingView) {
  if (m.status === "approved") return "var(--stamp)";
  if (m.status === "rejected") return "var(--manual)";
  return ROUTE_COLOR[m.route];
}

export default function MappingCanvas({ state, focusedCard, onFocus, reveal = Infinity }: {
  state: SessionState;
  focusedCard: string | null;
  onFocus: (cardId: string) => void;
  reveal?: number;
}) {
  const { nodes, edges } = useMemo(() => {
    const shown = (i: number) => i < reveal;
    const mapped = new Set(state.mappings.flatMap((m, i) => (m.status === "rejected" || !shown(i) ? [] : m.targets)));
    const scanning = reveal < state.mappings.length ? reveal : -1;
    const nodes: Node[] = [];
    state.mappings.forEach((m, i) =>
      nodes.push({
        id: `s-${i}`, type: "source", position: { x: 0, y: i * ROW }, draggable: false,
        data: { label: m.source, focused: scanning >= 0 ? i === scanning : m.card === focusedCard, none: shown(i) && m.targets.length === 0, onPick: () => onFocus(m.card) },
      }),
    );
    const offset = Math.max(0, ((state.mappings.length - state.schema.fields.length) * ROW) / 2);
    state.schema.fields.forEach((f, j) =>
      nodes.push({
        id: `f-${f.name}`, type: "field", position: { x: 420, y: offset + j * ROW }, draggable: false,
        data: { label: f.name.replace(/_/g, " "), required: f.required, empty: !mapped.has(f.name), type: f.type },
      }),
    );
    const edges: Edge[] = [];
    state.mappings.forEach((m, i) => {
      if (m.status === "rejected" || !shown(i)) return;
      m.targets.forEach((t) =>
        edges.push({
          id: `e-${i}-${t}`, source: `s-${i}`, target: `f-${t}`, type: "default",
          animated: scanning < 0 && m.card === focusedCard,
          style: {
            stroke: edgeColor(m),
            strokeWidth: 1 + 4 * m.probability,
            opacity: focusedCard && m.card !== focusedCard ? 0.35 : 0.95,
          },
        }),
      );
    });
    return { nodes, edges };
  }, [state, focusedCard, onFocus, reveal]);

  return (
    <div className="canvas-wrap">
      <div className="canvas-legend" aria-hidden>
        <span><i style={{ background: "var(--auto)" }} />auto-applied</span>
        <span><i style={{ background: "var(--review)" }} />review</span>
        <span><i style={{ background: "var(--manual)" }} />needs you</span>
        <span><i style={{ background: "var(--stamp)" }} />approved</span>
        <span>Thicker lines are more confident</span>
      </div>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.06 }}
        nodesConnectable={false}
        elementsSelectable={false}
        panOnScroll
        zoomOnScroll={false}
        proOptions={{ hideAttribution: true }}
        minZoom={0.3}
      />
    </div>
  );
}
