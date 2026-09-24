import type { AgentEvent, EventType } from "@/lib/types/events";

const LABELS: Record<EventType, string> = {
  planning_started: "Planning the analysis",
  retrieval_started: "Retrieving evidence",
  retrieval_completed: "Evidence selected",
  reranking_started: "Reranking candidates",
  research_started: "Synthesizing evidence",
  critic_started: "Checking claim support",
  risk_started: "Assessing risks",
  answer_started: "Composing the decision",
  evaluation_started: "Scoring the answer",
  answer_completed: "Analysis complete",
  workflow_failed: "Workflow failed",
  workflow_cancelled: "Analysis cancelled",
};

interface AgentTimelineProps {
  events: AgentEvent[];
  /**
   * Stream frames the client could not read (FE-013). Shown as a non-blocking note, so a contract
   * drift is visible instead of silently missing from the timeline.
   */
  invalidFrameCount?: number;
}

function InvalidFrameNote({ count }: { count: number }) {
  if (count === 0) {
    return null;
  }
  return (
    <p role="status" className="text-xs text-muted-foreground">
      Some progress updates could not be read ({count}). The final result is still loaded from the
      server.
    </p>
  );
}

export function AgentTimeline({ events, invalidFrameCount = 0 }: AgentTimelineProps) {
  if (events.length === 0) {
    return (
      <div className="space-y-1">
        <p className="text-sm text-muted-foreground">Waiting for the workflow to start…</p>
        <InvalidFrameNote count={invalidFrameCount} />
      </div>
    );
  }
  return (
    <div className="space-y-2">
      <ol className="space-y-2" aria-label="Agent timeline">
        {events.map((event) => (
          <li key={event.id} className="flex items-center gap-2 text-sm">
            <span
              className={
                event.event_type === "workflow_failed"
                  ? "h-2 w-2 rounded-full bg-destructive"
                  : "h-2 w-2 rounded-full bg-primary"
              }
              aria-hidden
            />
            <span>{LABELS[event.event_type]}</span>
          </li>
        ))}
      </ol>
      <InvalidFrameNote count={invalidFrameCount} />
    </div>
  );
}
