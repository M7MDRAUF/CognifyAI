import {
  STATUS_VISUALS,
  StatusIcon,
  stageStatusText,
} from "@/components/chat/pipeline/stage-visuals";
import {
  type PipelineModel,
  type PipelineStage,
  type PipelineStageId,
  STAGE_LABELS,
  STAGE_TECHNICAL_LABELS,
  type StageRound,
} from "@/lib/chat/pipeline";
import type { AgentEvent, EventType } from "@/lib/types/events";
import { providerLabel } from "@/lib/types/llm";
import { cn } from "@/lib/utils";
import { EVALUATOR_SCORE_CAPTION, formatLatency } from "@/lib/utils/format";

/** What each agent does: one fixed, safe sentence per stage (plan UDP2-T02). */
export const STAGE_DESCRIPTIONS: Readonly<Record<PipelineStageId, string>> = {
  planner: "Turns the question into a retrieval plan.",
  retriever: "Finds candidate evidence with semantic and keyword search.",
  reranker: "Orders the candidates by relevance to the question.",
  researcher: "Synthesises the selected evidence into findings.",
  critic: "Checks each claim against the evidence and can ask for more.",
  risk: "Assesses the risks the findings raise.",
  decision: "Writes the recommendation with its citations.",
  evaluator: "Scores the answer; its scores are a model's judgement.",
};

/** A stage's events, worded as the timeline words them (`agent-timeline.tsx`). */
const ACTIVITY_LABELS: Partial<Record<EventType, string>> = {
  planning_started: "Planning the analysis",
  retrieval_started: "Retrieving evidence",
  reranking_started: "Reranking candidates",
  retrieval_completed: "Evidence selected",
  research_started: "Synthesizing evidence",
  critic_started: "Checking claim support",
  risk_started: "Assessing risks",
  answer_started: "Composing the decision",
  evaluation_started: "Scoring the answer",
};

/** The stage of an event's producer: its agent, else the retrieval component that sent it. */
const STAGE_OF_PRODUCER: Readonly<Record<string, PipelineStageId>> = {
  planner: "planner",
  retriever: "retriever",
  reranker: "reranker",
  researcher: "researcher",
  critic: "critic",
  risk: "risk",
  final_decision: "decision",
  evaluator: "evaluator",
};

function producedBy(event: AgentEvent): PipelineStageId | null {
  const producer = event.agent_name ?? event.component;
  return producer === null || producer === undefined ? null : (STAGE_OF_PRODUCER[producer] ?? null);
}

function roundText(round: unknown): string | null {
  if (typeof round !== "number") return null;
  return round === 0 ? "initial round" : `expansion round ${String(round)}`;
}

/** Round 0 is the initial retrieval; each later round expands it on the critic's feedback. */
function roundName(round: number): string {
  return round === 0 ? "Round 1" : `Round ${String(round + 1)} (expansion)`;
}

/** A round's facts: its status, and what the stream and the records say about it (AST-22). */
function RoundFacts({ round }: { round: StageRound }) {
  const facts = [STATUS_VISUALS[round.status].label];
  if (round.candidates !== null) facts.push(`${String(round.candidates)} candidates`);
  if (round.selected !== null) facts.push(`${String(round.selected)} selected`);
  // A latency is recorded when the round's step closes, as the steps table shows it.
  if (round.latencyMs !== null && (round.status === "completed" || round.status === "failed")) {
    facts.push(formatLatency(round.latencyMs));
  }
  return (
    <li>
      <span className="font-medium">{roundName(round.round)}</span>
      <span className="text-muted-foreground"> · {facts.join(" · ")}</span>
    </li>
  );
}

interface StageFocusCardProps {
  stage: PipelineStage;
  /** The run's model, for the run-level notes a stage's card carries. */
  model: PipelineModel;
  /** The stream's events, for the stage's own activity lines. */
  events: readonly AgentEvent[];
  panelId: string;
  /** The selected tab, which names this panel. */
  tabId: string;
}

/**
 * The selected stage's safe details (UXR-15): what the agent does, its status in words, its rounds
 * with the stream's own facts, its recorded latency and model, and the events it produced. It
 * shows no prompt, input, output, normalised question or reasoning, which the detail API does not
 * carry either. The title is a paragraph, not a heading, so the page's heading order is kept, and
 * a reserved height keeps the layout still when the selection changes.
 */
export function StageFocusCard({ stage, events, panelId, tabId }: StageFocusCardProps) {
  // One recorded step: its latency and model. The retriever's rounds carry their own instead.
  const record = stage.records.length === 1 ? stage.records[0] : undefined;
  const latency =
    record !== undefined && (record.status === "completed" || record.status === "failed")
      ? formatLatency(record.latencyMs)
      : null;
  const provider = record?.provider ?? null;
  const recordedModel = record?.model ?? null;
  const modelText =
    provider !== null && recordedModel !== null
      ? `${providerLabel(provider)} · ${recordedModel}`
      : null;
  // A held stop request is a warning on the stage still running (plan section 7).
  const tone =
    stage.status === "running" && stage.stopRequested
      ? "text-amber-700"
      : STATUS_VISUALS[stage.status].tone;
  const activity = events.filter(
    (event) => producedBy(event) === stage.id && ACTIVITY_LABELS[event.event_type] !== undefined,
  );
  return (
    <div
      role="tabpanel"
      id={panelId}
      aria-labelledby={tabId}
      tabIndex={0}
      className="min-h-36 space-y-3 rounded-lg border p-4 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
    >
      <div className="space-y-1">
        <p className="font-medium text-foreground">
          {STAGE_LABELS[stage.id]}{" "}
          <span className="text-xs font-normal text-muted-foreground">
            {STAGE_TECHNICAL_LABELS[stage.id]}
          </span>
        </p>
        <p className={cn("flex items-center gap-1.5 text-xs", tone)}>
          <StatusIcon stage={stage} />
          {stageStatusText(stage)}
        </p>
      </div>
      <p className="text-muted-foreground">{STAGE_DESCRIPTIONS[stage.id]}</p>
      {stage.id === "evaluator" && (
        <p className="text-xs text-muted-foreground">{EVALUATOR_SCORE_CAPTION}</p>
      )}
      {(latency !== null || modelText !== null) && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
          {latency !== null && (
            <>
              <dt className="text-muted-foreground">Latency</dt>
              <dd>{latency}</dd>
            </>
          )}
          {modelText !== null && (
            <>
              <dt className="text-muted-foreground">Model</dt>
              <dd>{modelText}</dd>
            </>
          )}
        </dl>
      )}
      {stage.rounds.length > 0 && (
        <ul aria-label="Rounds" className="space-y-0.5 text-xs">
          {stage.rounds.map((round) => (
            <RoundFacts key={round.round} round={round} />
          ))}
        </ul>
      )}
      {activity.length > 0 && (
        <ul aria-label="Activity" className="space-y-0.5 text-xs text-muted-foreground">
          {activity.map((event) => {
            const round = roundText(event.payload.round);
            return (
              <li key={event.id}>
                {ACTIVITY_LABELS[event.event_type]}
                {round !== null && ` · ${round}`}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
