"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { AgentTimeline } from "@/components/agents/agent-timeline";
import { WorkflowGraph } from "@/components/agents/workflow-graph";
import { AnswerView } from "@/components/chat/answer-view";
import { CitationsPanel } from "@/components/chat/citations-panel";
import { EvaluationPanel } from "@/components/chat/evaluation-panel";
import { QueryHistoryPanel } from "@/components/chat/query-history-panel";
import { QuestionForm } from "@/components/chat/question-form";
import { ChatPrivacyNotice } from "@/components/privacy/data-processing-notice";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api/client";
import { cancelQuery, getQueryDetail, submitQuery } from "@/lib/api/queries";
import { useLlmConfig } from "@/lib/hooks/use-llm-config";
import { useQueryRunEvents } from "@/lib/hooks/use-query-run-events";
import { useSubmitLock } from "@/lib/hooks/use-submit-lock";
import type { QueryCreateInput } from "@/lib/types/query";

const RUN_ID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * The `run` search parameter, validated before it can reach any request: a UUID, nothing (no run
 * selected), or invalid (shown as an error rather than sent to the backend).
 */
export function parseRunParam(value: string | null | undefined): {
  runId: string | null;
  invalid: boolean;
} {
  if (value === null || value === undefined || value === "") {
    return { runId: null, invalid: false };
  }
  return RUN_ID_PATTERN.test(value)
    ? { runId: value.toLowerCase(), invalid: false }
    : { runId: null, invalid: true };
}

/** Puts the viewed run in the address bar without a history entry (Next.js native History API). */
function writeRunToUrl(runId: string): void {
  window.history.replaceState(null, "", `?run=${runId}`);
}

interface ChatViewProps {
  projectId: string;
  /** The raw `?run=` value of the page URL, if any (FE-011). */
  initialRunParam?: string | null;
}

export function ChatView({ projectId, initialRunParam = null }: ChatViewProps) {
  const queryClient = useQueryClient();
  const [runParam, setRunParam] = useState(initialRunParam);
  const [queryRunId, setQueryRunId] = useState<string | null>(
    () => parseRunParam(initialRunParam).runId,
  );
  const [invalidRunParam, setInvalidRunParam] = useState(
    () => parseRunParam(initialRunParam).invalid,
  );
  // A run this view started, or picked from this project's own history, is known to belong here.
  // A run named only by the URL is confirmed against its detail first (FE-011, isolation).
  const [trustedRunId, setTrustedRunId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const runHeadingRef = useRef<HTMLHeadingElement>(null);
  // Set when a history pick should move focus to the run it opened (not for a new submission).
  const focusRunRef = useRef(false);

  // A real navigation to another `?run=` (a link, back/forward) re-renders the page with a new
  // value; follow it. Our own `replaceState` does not change this prop.
  if (initialRunParam !== runParam) {
    setRunParam(initialRunParam);
    const parsed = parseRunParam(initialRunParam);
    setQueryRunId(parsed.runId);
    setInvalidRunParam(parsed.invalid);
  }

  const showRun = (id: string, options: { focus: boolean }) => {
    setQueryRunId(id);
    setTrustedRunId(id);
    setInvalidRunParam(false);
    focusRunRef.current = options.focus;
    writeRunToUrl(id);
  };

  useEffect(() => {
    if (focusRunRef.current) {
      runHeadingRef.current?.focus();
      focusRunRef.current = false;
    }
  }, [queryRunId]);

  const runTrusted = queryRunId !== null && queryRunId === trustedRunId;
  const [streamIsComplete, setStreamIsComplete] = useState(false);
  const detail = useQuery({
    queryKey: ["query", queryRunId],
    queryFn: () => getQueryDetail(queryRunId ?? ""),
    // A URL run is read at once, to confirm it exists in this project before anything streams.
    enabled: queryRunId !== null && (streamIsComplete || !runTrusted),
  });
  const runNotFound =
    queryRunId !== null &&
    !runTrusted &&
    ((detail.error instanceof ApiError && detail.error.status === 404) ||
      (detail.data !== undefined && detail.data.project_id !== projectId));
  const runConfirmed = queryRunId !== null && (runTrusted || detail.data?.project_id === projectId);
  const streamRunId = runConfirmed ? queryRunId : null;
  // Run creation is not idempotent (known limitation 4): each accepted POST is a billed run.
  const submitLock = useSubmitLock();

  const { events, isComplete, streamStatus, invalidFrames, retry } = useQueryRunEvents(
    streamRunId,
    () => {
      if (queryRunId !== null) {
        void queryClient.invalidateQueries({ queryKey: ["query", queryRunId] });
      }
      // The history lists this run too; without a refetch it stays "running" (FE-029).
      void queryClient.invalidateQueries({ queryKey: ["queries", projectId] });
    },
  );

  if (isComplete !== streamIsComplete) {
    setStreamIsComplete(isComplete);
  }

  // Capability lookup is static for the life of the process. A failure leaves the config
  // undefined with status "error", which locks the model selector — and, crucially, is told
  // apart from "the backend reports nothing configured" everywhere it is rendered.
  const capability = useLlmConfig();

  const mutation = useMutation({
    mutationFn: (input: QueryCreateInput) => submitQuery(projectId, input),
    onSuccess: (run) => {
      setError(null);
      showRun(run.id, { focus: false });
      void queryClient.invalidateQueries({ queryKey: ["queries", projectId] });
    },
    onError: (cause: unknown) => {
      // Released at once, so the 409 capacity message renders and the user can ask again.
      submitLock.release();
      setError(cause instanceof ApiError ? cause.message : "Could not start the analysis.");
    },
  });

  const cancelMutation = useMutation({
    mutationFn: (id: string) => cancelQuery(id),
    onError: (cause: unknown) => {
      // A 409 query_run_not_cancellable means the run finished a moment before the click
      // landed — a normal race, not a failure. The stream's terminal event (already in
      // flight) drives the UI from here, so there is nothing to surface.
      if (cause instanceof ApiError && cause.code === "query_run_not_cancellable") {
        return;
      }
      setError(cause instanceof ApiError ? cause.message : "Could not stop the analysis.");
    },
  });

  // A stream that failed past the polling bound no longer counts as running: the form is free
  // again and the failure below says what is known (FE-002).
  const running = streamRunId !== null && !isComplete && streamStatus !== "failed";
  // Nothing of a run is shown until it is confirmed to belong to this project.
  const result = runConfirmed ? detail.data : undefined;

  // Held from the click until the run it started stops running; released here rather than in
  // `onSettled`, which fires before the re-render that disables the form.
  const { release: releaseSubmitLock } = submitLock;
  useEffect(() => {
    if (!running && !mutation.isPending) {
      releaseSubmitLock();
    }
  }, [running, mutation.isPending, releaseSubmitLock]);

  return (
    <div className="space-y-6">
      <h2 className="text-2xl font-semibold tracking-tight">Ask a question</h2>
      <ChatPrivacyNotice llmConfig={capability.config} capabilityStatus={capability.status} />
      <QuestionForm
        disabled={mutation.isPending || running}
        llmConfig={capability.config}
        capabilityStatus={capability.status}
        onSubmit={(input) => {
          if (!submitLock.acquire()) {
            return;
          }
          mutation.mutate(input);
        }}
      />
      {error !== null && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}

      <QueryHistoryPanel
        projectId={projectId}
        currentQueryRunId={queryRunId}
        onSelectQuery={(id) => {
          showRun(id, { focus: true });
          setError(null);
        }}
      />

      {invalidRunParam && (
        <p role="alert" className="text-sm text-destructive">
          This link does not point to a valid analysis. Check the address, or pick a run from the
          history.
        </p>
      )}
      {runNotFound && (
        <p role="alert" className="text-sm text-destructive">
          This analysis could not be found in this project. It may have been deleted, or the link is
          wrong.
        </p>
      )}

      {streamRunId !== null && (
        <section className="space-y-4" aria-labelledby="selected-analysis-heading">
          <h3
            id="selected-analysis-heading"
            ref={runHeadingRef}
            tabIndex={-1}
            className="text-lg font-semibold tracking-tight focus-visible:outline-2 focus-visible:outline-offset-2"
          >
            Selected analysis
          </h3>
          <WorkflowGraph events={events} />
          <AgentTimeline
            events={events}
            invalidFrameCount={
              invalidFrames.unknown_event +
              invalidFrames.invalid_json +
              invalidFrames.invalid_schema
            }
          />
          {streamStatus === "recovering" && !isComplete && (
            <p role="status" className="text-sm text-muted-foreground">
              Live progress was interrupted. Checking the analysis status…
            </p>
          )}
          {streamStatus === "failed" && !isComplete && (
            <div role="alert" className="space-y-2 text-sm text-destructive">
              <p>
                Live progress for this analysis is unavailable, and it has not reported a final
                state yet. It may still be running.
              </p>
              <Button type="button" variant="outline" size="sm" onClick={retry}>
                Reconnect
              </Button>
            </div>
          )}
          {running && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={cancelMutation.isPending}
              onClick={() => {
                cancelMutation.mutate(streamRunId);
              }}
            >
              {cancelMutation.isPending ? "Stopping…" : "Stop"}
            </Button>
          )}
        </section>
      )}

      {result?.status === "failed" && (
        <p role="alert" className="text-sm text-destructive">
          {result.error_message ?? "The analysis failed."}
        </p>
      )}

      {result?.status === "cancelled" && (
        <p className="text-sm text-muted-foreground">Analysis cancelled.</p>
      )}

      {result?.status === "completed" && result.answer_markdown !== null && (
        <section className="space-y-4">
          <AnswerView markdown={result.answer_markdown} />
          <div className="grid gap-4 md:grid-cols-2">
            <CitationsPanel citations={result.citations} />
            <EvaluationPanel evaluation={result.evaluation} />
          </div>
        </section>
      )}
    </div>
  );
}
