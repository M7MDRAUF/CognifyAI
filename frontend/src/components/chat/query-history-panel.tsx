"use client";

import { useQuery } from "@tanstack/react-query";

import { listQueries } from "@/lib/api/queries";
import { providerLabel } from "@/lib/types/llm";
import { formatDateTime } from "@/lib/utils/dates";

interface QueryHistoryPanelProps {
  projectId: string;
  currentQueryRunId: string | null;
  onSelectQuery: (queryRunId: string) => void;
}

export function QueryHistoryPanel({
  projectId,
  currentQueryRunId,
  onSelectQuery,
}: QueryHistoryPanelProps) {
  const { data: queries, isError } = useQuery({
    queryKey: ["queries", projectId],
    queryFn: () => listQueries(projectId),
  });

  if (isError) {
    return null;
  }

  const pastQueries = (queries ?? []).filter((q) => q.id !== currentQueryRunId);

  if (pastQueries.length === 0) {
    return null;
  }

  return (
    <section aria-label="Query history" className="space-y-2">
      <h3 className="text-sm font-medium text-muted-foreground">Previous queries</h3>
      <ul className="space-y-1">
        {pastQueries.map((query) => (
          <li key={query.id}>
            <button
              type="button"
              onClick={() => {
                onSelectQuery(query.id);
              }}
              className="flex w-full items-start justify-between gap-2 rounded-md px-3 py-2 text-left text-sm hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:rounded-md"
            >
              <span className="min-w-0 flex-1">
                <span className="block truncate">{query.question}</span>
                <span className="text-xs text-muted-foreground">
                  {query.status} · {formatDateTime(query.created_at)}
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
    </section>
  );
}
