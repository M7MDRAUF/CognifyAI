"use client";

import { useId, useMemo, useState } from "react";

import { AgentTimeline } from "@/components/agents/agent-timeline";
import { AgentPipeline, stageTabId } from "@/components/chat/pipeline/agent-pipeline";
import { StageFocusCard } from "@/components/chat/pipeline/stage-focus-card";
import { RunStatusBar, runPhaseSummary } from "@/components/chat/run-status-bar";
import {
  type PipelineModel,
  type PipelineRunInput,
  type PipelineStageId,
  derivePipeline,
} from "@/lib/chat/pipeline";
import type { StreamStatus } from "@/lib/hooks/use-query-run-events";
import type { AgentEvent } from "@/lib/types/events";

/**
 * The stage the selection follows until the person chooses one: the running stage, then the
 * failed one, then the last stage the run reached.
 */
function followedStage(model: PipelineModel): PipelineStageId {
  if (model.runningStage !== null) return model.runningStage;
  const failed = model.stages.find(
    (stage) => stage.status === "failed" || stage.status === "interrupted",
  );
  if (failed !== undefined) return failed.id;
  const reached = model.stages.filter(
    (stage) => stage.status !== "pending" && stage.status !== "not_run",
  );
  return reached.at(-1)?.id ?? "planner";
}

interface AgentPipelineSectionProps {
  /** The stream's events, de-duplicated across subscriptions (UDP1-T02). */
  events: readonly AgentEvent[];
  /** The run's detail, once read. */
  run: PipelineRunInput | undefined;
  /** The view's held Stop request for this run (UDP1-T03). */
  stopRequested: boolean;
  streamStatus: StreamStatus;
  invalidFrameCount: number;
  /** The run can be stopped now. */
  showStop: boolean;
  onStop: () => void;
}

/**
 * The selected run's pipeline area, keyed by run id so no selection outlives its run. It derives
 * the stage model once per change of its inputs (plan section 17) and renders the status bar, the
 * eight stage tabs, the selected stage's card and the chronological timeline, whose polite line
 * stays the page's one announcer.
 */
export function AgentPipelineSection({
  events,
  run,
  stopRequested,
  streamStatus,
  invalidFrameCount,
  showStop,
  onStop,
}: AgentPipelineSectionProps) {
  const panelId = useId();
  const [chosen, setChosen] = useState<PipelineStageId | null>(null);
  const model = useMemo(
    () => derivePipeline(events, run, stopRequested),
    [events, run, stopRequested],
  );
  const selectedId = chosen ?? followedStage(model);
  return (
    <div className="space-y-4">
      <RunStatusBar
        summary={runPhaseSummary(model, streamStatus)}
        showStop={showStop}
        stopRequested={stopRequested}
        onStop={onStop}
      />
      <AgentPipeline model={model} selectedId={selectedId} onSelect={setChosen} panelId={panelId} />
      {/* The model always holds all eight stages, so exactly one card renders. */}
      {model.stages
        .filter((stage) => stage.id === selectedId)
        .map((stage) => (
          <StageFocusCard
            key={stage.id}
            stage={stage}
            model={model}
            events={events}
            panelId={panelId}
            tabId={stageTabId(panelId, stage.id)}
          />
        ))}
      <AgentTimeline events={events} invalidFrameCount={invalidFrameCount} />
    </div>
  );
}
