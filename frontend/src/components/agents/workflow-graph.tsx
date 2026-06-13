"use client";

import { Background, type Edge, type Node, ReactFlow } from "@xyflow/react";
import { useMemo } from "react";

import type { AgentEvent, EventType } from "@/lib/types/events";

import "@xyflow/react/dist/style.css";

const STAGES: { id: string; label: string; triggers: EventType[] }[] = [
  { id: "planner", label: "Planner", triggers: ["planning_started"] },
  { id: "retriever", label: "Retriever", triggers: ["retrieval_started", "retrieval_completed"] },
  { id: "researcher", label: "Researcher", triggers: ["research_started"] },
  { id: "critic", label: "Critic", triggers: ["critic_started"] },
  { id: "risk", label: "Risk", triggers: ["risk_started"] },
  { id: "final_decision", label: "Decision", triggers: ["answer_started"] },
  { id: "evaluator", label: "Evaluator", triggers: ["evaluation_started"] },
];

function reachedStages(events: AgentEvent[]): Set<string> {
  const seen = new Set<EventType>(events.map((event) => event.event_type));
  const reached = new Set<string>();
  for (const stage of STAGES) {
    if (stage.triggers.some((trigger) => seen.has(trigger))) {
      reached.add(stage.id);
    }
  }
  return reached;
}

export function WorkflowGraph({ events }: { events: AgentEvent[] }) {
  const { nodes, edges } = useMemo(() => {
    const reached = reachedStages(events);
    const builtNodes: Node[] = STAGES.map((stage, index) => ({
      id: stage.id,
      position: { x: index * 140, y: 0 },
      data: { label: stage.label },
      style: {
        border: "1px solid var(--border)",
        borderRadius: 8,
        padding: 6,
        fontSize: 12,
        background: reached.has(stage.id) ? "var(--primary)" : "var(--muted)",
        color: reached.has(stage.id) ? "var(--primary-foreground)" : "var(--muted-foreground)",
      },
    }));
    const builtEdges: Edge[] = STAGES.slice(1).map((stage, index) => ({
      id: `${STAGES[index]?.id ?? ""}-${stage.id}`,
      source: STAGES[index]?.id ?? "",
      target: stage.id,
    }));
    return { nodes: builtNodes, edges: builtEdges };
  }, [events]);

  return (
    <div className="h-32 rounded-lg border" aria-label="Workflow graph">
      <ReactFlow nodes={nodes} edges={edges} fitView proOptions={{ hideAttribution: true }}>
        <Background />
      </ReactFlow>
    </div>
  );
}
