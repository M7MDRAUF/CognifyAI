import {
  STAGE_ICONS,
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
} from "@/lib/chat/pipeline";
import { cn } from "@/lib/utils";

/** The id of a stage's tab, which the panel names as its label (`aria-labelledby`). */
export function stageTabId(panelId: string, stage: PipelineStageId): string {
  return `${panelId}-tab-${stage}`;
}

/** The line from the previous stage: decorative, and shown only in the one-row layout. */
function PipelineConnector({ active }: { active: boolean }) {
  return (
    <span
      aria-hidden
      data-connector
      data-active={active ? "true" : "false"}
      className={cn(
        "pointer-events-none absolute top-1/2 -left-2 hidden h-px w-2 lg:block",
        active ? "bg-primary" : "bg-border",
      )}
    />
  );
}

interface StageTabProps {
  stage: PipelineStage;
  selected: boolean;
  panelId: string;
  onSelect: (id: PipelineStageId) => void;
  /** The first stage has no connector before it. */
  first: boolean;
}

/**
 * One stage: its agent's icon and name, and one status line with the status's icon. The name and
 * the status are also the tab's accessible name; the backend's step name is its `title`. Every
 * status keeps the same box, so a status change moves nothing (UXR-21).
 */
function StageTab({ stage, selected, panelId, onSelect, first }: StageTabProps) {
  const visual = STATUS_VISUALS[stage.status];
  const AgentIcon = STAGE_ICONS[stage.id];
  const label = STAGE_LABELS[stage.id];
  const status = stageStatusText(stage);
  // A held stop request is a warning on the stage still running (plan section 7).
  const tone = stage.status === "running" && stage.stopRequested ? "text-amber-700" : visual.tone;
  // In the one-row layout (from 1024 px) a tab is about 115 px wide, so its padding and name are
  // a little smaller there: the name keeps its whole width, and the longest status ("Unavailable
  // — the answer stands") gets three lines.
  return (
    <button
      type="button"
      role="tab"
      id={stageTabId(panelId, stage.id)}
      aria-selected={selected}
      aria-controls={panelId}
      aria-label={`${label}: ${status}`}
      tabIndex={selected ? 0 : -1}
      title={STAGE_TECHNICAL_LABELS[stage.id]}
      onClick={() => {
        onSelect(stage.id);
      }}
      className={cn(
        "relative flex h-18 w-full min-w-0 cursor-pointer flex-col justify-center gap-1 rounded-md border px-2.5 text-left transition-colors hover:bg-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring lg:h-20 lg:px-2",
        visual.border,
        selected &&
          "after:absolute after:inset-x-2.5 after:bottom-0 after:h-0.5 after:rounded-full after:bg-primary lg:after:inset-x-2",
      )}
    >
      {!first && (
        <PipelineConnector active={stage.status !== "pending" && stage.status !== "not_run"} />
      )}
      <span className="flex min-w-0 items-center gap-1.5 text-sm font-medium text-foreground lg:gap-1">
        <AgentIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
        <span className="truncate lg:text-[13px]">{label}</span>
      </span>
      <span className={cn("flex min-w-0 items-start gap-1.5 text-xs lg:gap-1", tone)}>
        <StatusIcon stage={stage} />
        <span className="line-clamp-2 lg:line-clamp-3">{status}</span>
      </span>
    </button>
  );
}

interface AgentPipelineProps {
  model: PipelineModel;
  selectedId: PipelineStageId;
  onSelect: (id: PipelineStageId) => void;
  /** The id of the panel the tabs control (the stage focus card). */
  panelId: string;
}

/**
 * The run's eight stages as an ARIA tablist (plan section 21.5), in workflow order, replacing the
 * React Flow chain (DEC-UDP-03). Every status is written, with an icon and a section 7 tone
 * (UXR-20), and only the selected tab is a tab stop. One column below 640 px, a 4x2 grid from
 * 640 px, one row from 1024 px (UXR-24).
 */
export function AgentPipeline({ model, selectedId, onSelect, panelId }: AgentPipelineProps) {
  return (
    <div
      role="tablist"
      aria-label="Agent pipeline"
      className="grid grid-cols-1 gap-2 sm:grid-cols-4 lg:grid-cols-8"
    >
      {model.stages.map((stage, index) => (
        <StageTab
          key={stage.id}
          stage={stage}
          selected={stage.id === selectedId}
          panelId={panelId}
          onSelect={onSelect}
          first={index === 0}
        />
      ))}
    </div>
  );
}
