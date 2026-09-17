"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { AgentTimeline } from "@/components/agents/agent-timeline";
import { WorkflowGraph } from "@/components/agents/workflow-graph";
import { AnswerView } from "@/components/chat/answer-view";
import { CitationsPanel } from "@/components/chat/citations-panel";
import { DismissiblePrivacyNotice } from "@/components/chat/dismissible-privacy-notice";
import { EvaluationPanel } from "@/components/chat/evaluation-panel";
import { QueryHistoryPanel } from "@/components/chat/query-history-panel";
import { QuestionForm } from "@/components/chat/question-form";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api/client";
import { getLlmConfig } from "@/lib/api/llm";
import { cancelQuery, getQueryDetail, submitQuery } from "@/lib/api/queries";
import { useQueryRunEvents } from "@/lib/hooks/use-query-run-events";
import type { QueryCreateInput } from "@/lib/types/query";

export function ChatView({ projectId }: { projectId: string }) {
  const queryClient = useQueryClient();
  const [queryRunId, setQueryRunId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const { events, isComplete } = useQueryRunEvents(queryRunId, () => {
    if (queryRunId !== null) {
      void queryClient.invalidateQueries({ queryKey: ["query", queryRunId] });
    }
  });

  // Capability lookup is static for the life of the process; a failure simply
  // leaves llmConfig undefined, which locks the model selector.
  const llmConfig = useQuery({
    queryKey: ["llm-config"],
    queryFn: getLlmConfig,
    staleTime: Infinity,
    retry: false,
  });

  const detail = useQuery({
    queryKey: ["query", queryRunId],
    queryFn: () => getQueryDetail(queryRunId ?? ""),
    enabled: queryRunId !== null && isComplete,
  });

  const mutation = useMutation({
    mutationFn: (input: QueryCreateInput) => submitQuery(projectId, input),
    onSuccess: (run) => {
      setError(null);
      setQueryRunId(run.id);
      void queryClient.invalidateQueries({ queryKey: ["queries", projectId] });
    },
    onError: (cause: unknown) => {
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

  const running = queryRunId !== null && !isComplete;
  const result = detail.data;

  return (
    <div className="space-y-6">
      <h2 className="text-2xl font-semibold tracking-tight">Ask a question</h2>
      <DismissiblePrivacyNotice />
      <QuestionForm
        disabled={mutation.isPending || running}
        llmConfig={llmConfig.data}
        onSubmit={(input) => {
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
          setQueryRunId(id);
          setError(null);
        }}
      />

      {queryRunId !== null && (
        <section className="space-y-4">
          <WorkflowGraph events={events} />
          <AgentTimeline events={events} />
          {running && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={cancelMutation.isPending}
              onClick={() => {
                cancelMutation.mutate(queryRunId);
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
