"use client";

import { Background, type Edge, type Node, ReactFlow } from "@xyflow/react";
import { type CSSProperties, useMemo } from "react";

import { AGENT_LABELS } from "@/components/chat/agent-runs-panel";
import type { AgentEvent, EventType } from "@/lib/types/events";
import type { AgentName, AgentRun, QueryRunStatus } from "@/lib/types/query";

import "@xyflow/react/dist/style.css";

const STAGES: readonly AgentName[] = [
  "planner",
  "retriever",
  "researcher",
  "critic",
  "risk",
  "final_decision",
  "evaluator",
];

/** The stage each start event opens. Reranking is part of the retrieval stage. */
const STARTED_BY: Partial<Record<EventType, AgentName>> = {
  planning_started: "planner",
  retrieval_started: "retriever",
  reranking_started: "retriever",
  research_started: "researcher",
  critic_started: "critic",
  risk_started: "risk",
  answer_started: "final_decision",
  evaluation_started: "evaluator",
};

export type StageState = "pending" | "running" | "completed" | "failed" | "cancelled";

export interface StageStatus {
  state: StageState;
  /** Attempts recorded for the stage's latest step; 0 when unknown (no row yet). */
  attempts: number;
}

interface RunOutcome {
  status: QueryRunStatus;
  agent_runs: readonly AgentRun[];
}

/** From the run's recorded steps, once it has finished (FE-012). */
function statesFromRuns(run: RunOutcome): Map<AgentName, StageStatus> {
  const states = new Map<AgentName, StageStatus>();
  for (const stage of STAGES) {
    const last = run.agent_runs.filter((row) => row.agent_name === stage).at(-1);
    const attempts = last?.attempt_count ?? 0;
    let state: StageState;
    if (last?.status === "completed" || last?.status === "failed") {
      state = last.status;
    } else if (run.status === "cancelled") {
      // The step in flight (left RUNNING by the cancel) and every step after it.
      state = "cancelled";
    } else if (last?.status === "running") {
      state = run.status === "failed" ? "failed" : "running";
    } else {
      state = "pending";
    }
    states.set(stage, { state, attempts });
  }
  return states;
}

/** From the event stream while the run is live: the latest opened stage is the running one. */
function statesFromEvents(events: readonly AgentEvent[]): Map<AgentName, StageStatus> {
  const states = new Map<AgentName, StageStatus>(
    STAGES.map((stage) => [stage, { state: "pending", attempts: 0 }]),
  );
  const set = (stage: AgentName, state: StageState) => {
    states.set(stage, { state, attempts: 0 });
  };
  let open: AgentName | null = null;
  for (const event of events) {
    const started = STARTED_BY[event.event_type];
    if (started !== undefined) {
      if (open !== null && open !== started) {
        set(open, "completed");
      }
      set(started, "running");
      open = started;
    } else if (event.event_type === "retrieval_completed") {
      set("retriever", "completed");
      if (open === "retriever") {
        open = null;
      }
    } else if (event.event_type === "answer_completed") {
      if (open !== null) {
        set(open, "completed");
      }
      open = null;
    } else if (event.event_type === "workflow_failed") {
      if (open !== null) {
        set(open, "failed");
      }
      open = null;
    } else if (event.event_type === "workflow_cancelled") {
      // The stage in flight and every stage not yet started.
      if (open !== null) {
        set(open, "cancelled");
      }
      for (const [stage, status] of states) {
        if (status.state === "pending") {
          set(stage, "cancelled");
        }
      }
      open = null;
    }
  }
  return states;
}

/**
 * Each stage's state: from `agent_runs` once the run has finished and its detail is loaded, and
 * from the events while it streams (FE-012). Exported for its unit tests.
 */
export function stageStates(
  events: readonly AgentEvent[],
  run?: RunOutcome,
): Map<AgentName, StageStatus> {
  return run !== undefined && run.status !== "running"
    ? statesFromRuns(run)
    : statesFromEvents(events);
}

const NODE_STYLE: Record<StageState, CSSProperties> = {
  pending: { background: "var(--muted)", color: "var(--muted-foreground)" },
  running: {
    background: "var(--background)",
    color: "var(--foreground)",
    border: "2px solid var(--primary)",
  },
  completed: { background: "var(--primary)", color: "var(--primary-foreground)" },
  failed: {
    background: "var(--background)",
    color: "var(--destructive)",
    border: "2px solid var(--destructive)",
  },
  cancelled: {
    background: "var(--muted)",
    color: "var(--muted-foreground)",
    border: "1px dashed var(--muted-foreground)",
  },
};

// Node width and gap chosen so seven stages never overlap (the default node is 150 px wide).
const NODE_WIDTH = 120;
const NODE_GAP = 30;

function stateText(status: StageStatus, runFinished: boolean): string {
  const word =
    status.state === "pending" ? (runFinished ? "not run" : "not started") : status.state;
  return status.attempts > 1 ? `${word} · ${String(status.attempts)} attempts` : word;
}

interface WorkflowGraphProps {
  events: readonly AgentEvent[];
  /** The run's detail once loaded; its `agent_runs` then decide each stage's state. */
  run?: RunOutcome;
}

export function WorkflowGraph({ events, run }: WorkflowGraphProps) {
  const { nodes, edges } = useMemo(() => {
    const states = stageStates(events, run);
    const runFinished = run !== undefined && run.status !== "running";
    const builtNodes: Node[] = STAGES.map((stage, index) => {
      const status = states.get(stage) ?? { state: "pending", attempts: 0 };
      return {
        id: stage,
        position: { x: index * (NODE_WIDTH + NODE_GAP), y: 0 },
        data: {
          // The state is written, not only coloured.
          label: (
            <>
              <span className="block font-medium">{AGENT_LABELS[stage]}</span>
              <span className="block text-[10px]">{stateText(status, runFinished)}</span>
            </>
          ),
        },
        style: {
          width: NODE_WIDTH,
          border: "1px solid var(--border)",
          borderRadius: 8,
          padding: 6,
          fontSize: 12,
          ...NODE_STYLE[status.state],
        },
      };
    });
    const builtEdges: Edge[] = STAGES.slice(1).map((stage, index) => ({
      id: `${STAGES[index] ?? ""}-${stage}`,
      source: STAGES[index] ?? "",
      target: stage,
    }));
    return { nodes: builtNodes, edges: builtEdges };
  }, [events, run]);

  // OD-06: the React Flow attribution is shown (hiding it logs a warning on every render).
  // OD-13 (FE-018): the graph is decorative; the timeline is the accessible source of progress.
  // `inert` takes the nodes and the attribution link out of the tab order and the accessibility
  // tree together (`aria-hidden` alone would leave that link focusable inside a hidden region).
  return (
    <div className="h-32 rounded-lg border" inert>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        fitView
        nodesFocusable={false}
        edgesFocusable={false}
        nodesDraggable={false}
        elementsSelectable={false}
      >
        <Background />
      </ReactFlow>
    </div>
  );
}
