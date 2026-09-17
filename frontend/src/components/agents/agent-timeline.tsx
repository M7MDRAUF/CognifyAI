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

export function AgentTimeline({ events }: { events: AgentEvent[] }) {
  if (events.length === 0) {
    return <p className="text-sm text-muted-foreground">Waiting for the workflow to start…</p>;
  }
  return (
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
  );
}
