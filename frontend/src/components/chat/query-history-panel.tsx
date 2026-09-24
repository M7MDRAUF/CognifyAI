"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { listQueries } from "@/lib/api/queries";
import { providerLabel } from "@/lib/types/llm";
import type { QueryRun } from "@/lib/types/query";
import { LocalTime } from "@/components/ui/local-time";

interface QueryHistoryPanelProps {
  projectId: string;
  currentQueryRunId: string | null;
  onSelectQuery: (queryRunId: string) => void;
}

// The list endpoint has no paging and returns every run with its full answer (FE-042). The panel
// renders a window of the newest runs and keeps only the fields a row shows.
const HISTORY_PAGE_SIZE = 20;

type HistoryRow = Pick<
  QueryRun,
  | "id"
  | "question"
  | "status"
  | "created_at"
  | "answer_model"
  | "resolved_provider"
  | "resolved_model_name"
  | "error_message"
>;

function historyRows(runs: QueryRun[]): HistoryRow[] {
  return runs.map((run) => ({
    id: run.id,
    question: run.question,
    status: run.status,
    created_at: run.created_at,
    answer_model: run.answer_model,
    resolved_provider: run.resolved_provider,
    resolved_model_name: run.resolved_model_name,
    error_message: run.error_message,
  }));
}

export function QueryHistoryPanel({
  projectId,
  currentQueryRunId,
  onSelectQuery,
}: QueryHistoryPanelProps) {
  const history = useQuery({
    queryKey: ["queries", projectId],
    queryFn: () => listQueries(projectId),
    select: historyRows,
  });
  const [shown, setShown] = useState(HISTORY_PAGE_SIZE);

  const heading = <h2 className="text-sm font-medium text-muted-foreground">Previous queries</h2>;

  // Loading, failure and an empty history are each told apart; a failure never hides the panel
  // (FE-028, Probe P-30 (b)).
  if (history.isPending) {
    return (
      <section aria-label="Query history" aria-busy="true" className="space-y-2">
        {heading}
        <p className="text-sm text-muted-foreground">Loading previous queries…</p>
      </section>
    );
  }

  if (history.isError) {
    return (
      <section aria-label="Query history" className="space-y-2">
        {heading}
        <div role="alert" className="space-y-2 text-sm text-destructive">
          <p>Previous queries could not be loaded. {history.error.message}</p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={history.isFetching}
            onClick={() => {
              void history.refetch();
            }}
          >
            {history.isFetching ? "Loading…" : "Try again"}
          </Button>
        </div>
      </section>
    );
  }

  // The run being viewed stays in the list, marked as the current one, so the history reads as the
  // project's complete record rather than losing an entry whenever it is opened (FE-030).
  const pastQueries = history.data;
  const visible = pastQueries.slice(0, shown);

  if (pastQueries.length === 0) {
    return (
      <section aria-label="Query history" className="space-y-2">
        {heading}
        <p className="text-sm text-muted-foreground">No previous queries yet.</p>
      </section>
    );
  }

  return (
    <section aria-label="Query history" className="space-y-2">
      {heading}
      <ul className="space-y-1">
        {visible.map((query) => (
          <li key={query.id}>
            <button
              type="button"
              aria-current={query.id === currentQueryRunId ? "true" : undefined}
              onClick={() => {
                onSelectQuery(query.id);
              }}
              className="flex w-full items-start justify-between gap-2 rounded-md px-3 py-2 text-left text-sm hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:rounded-md aria-[current=true]:bg-muted aria-[current=true]:font-medium"
            >
              <span className="min-w-0 flex-1">
                <span className="block truncate">{query.question}</span>
                <span className="text-xs text-muted-foreground">
                  {query.status} · <LocalTime iso={query.created_at} />
                </span>
                <span className="block text-xs text-muted-foreground">
                  {query.resolved_provider !== null &&
                  query.resolved_provider !== undefined &&
                  query.resolved_model_name !== null &&
                  query.resolved_model_name !== undefined
                    ? `${providerLabel(query.resolved_provider)} · ${query.resolved_model_name}`
                    : query.answer_model}
                </span>
                {query.status === "failed" && query.error_message !== null && (
                  <span className="block text-xs text-destructive truncate">
                    {query.error_message}
                  </span>
                )}
              </span>
              <span className="mt-0.5 shrink-0 text-muted-foreground" aria-hidden>
                ›
              </span>
            </button>
          </li>
        ))}
      </ul>
      {pastQueries.length > visible.length && (
        <div className="flex items-center justify-between gap-2 px-3 text-xs text-muted-foreground">
          <p>
            Showing {visible.length} of {pastQueries.length}.
          </p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              setShown((count) => count + HISTORY_PAGE_SIZE);
            }}
          >
            Show more
          </Button>
        </div>
      )}
    </section>
  );
}
