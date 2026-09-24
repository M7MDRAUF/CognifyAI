"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Markdown } from "@/components/ui/markdown";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError } from "@/lib/api/client";
import { listQueries } from "@/lib/api/queries";
import { generateReport, reportDownloadUrl } from "@/lib/api/reports";
import { useSubmitLock } from "@/lib/hooks/use-submit-lock";
import type { QueryRun } from "@/lib/types/query";
import type { Report } from "@/lib/types/report";
import { LocalTime } from "@/components/ui/local-time";

// The list endpoint has no paging and returns every run with its full answer (FE-042). The view
// keeps only the completed runs' question and time, and renders a window of the newest.
const COMPLETED_PAGE_SIZE = 20;

type CompletedRun = Pick<QueryRun, "id" | "question" | "created_at">;

function completedRuns(runs: QueryRun[]): CompletedRun[] {
  return runs
    .filter((run) => run.status === "completed")
    .map((run) => ({ id: run.id, question: run.question, created_at: run.created_at }));
}

export function ReportsView({ projectId }: { projectId: string }) {
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState(COMPLETED_PAGE_SIZE);
  const submitLock = useSubmitLock();

  const queries = useQuery({
    queryKey: ["queries", projectId],
    queryFn: () => listQueries(projectId),
    select: completedRuns,
  });

  const mutation = useMutation({
    mutationFn: generateReport,
    onSuccess: (generated) => {
      setError(null);
      setReport(generated);
    },
    onError: (cause: unknown) => {
      setError(cause instanceof ApiError ? cause.message : "Could not generate the report.");
    },
    onSettled: submitLock.release,
  });

  const completed = queries.data ?? [];

  // Loading, failure and "nothing completed yet" are three different facts (FE-010, Probe P-19).
  function completedQueries() {
    if (queries.isPending) {
      return (
        <div aria-busy="true" className="space-y-2">
          <p className="text-sm text-muted-foreground">Loading completed queries…</p>
          <div className="h-10 animate-pulse rounded-md bg-muted" />
        </div>
      );
    }
    if (queries.isError) {
      return (
        <div role="alert" className="space-y-2 text-sm text-destructive">
          <p>The completed queries could not be loaded. {queries.error.message}</p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={queries.isFetching}
            onClick={() => {
              void queries.refetch();
            }}
          >
            {queries.isFetching ? "Loading…" : "Try again"}
          </Button>
        </div>
      );
    }
    if (completed.length === 0) {
      return (
        <p className="text-sm text-muted-foreground">
          No completed queries yet. Go to the{" "}
          <Link
            href={`/projects/${projectId}/chat`}
            className="font-semibold underline hover:no-underline"
          >
            Chat tab
          </Link>{" "}
          to run your first analysis, then return here to generate a downloadable report.
        </p>
      );
    }
    return (
      <>
        <ul className="space-y-2">
          {completed.slice(0, shown).map((run) => (
            <li key={run.id} className="flex items-center justify-between gap-4 text-sm">
              <span>
                {run.question}{" "}
                <span className="text-muted-foreground">
                  (<LocalTime iso={run.created_at} />)
                </span>
              </span>
              <Button
                size="sm"
                disabled={mutation.isPending}
                onClick={() => {
                  if (!submitLock.acquire()) {
                    return;
                  }
                  mutation.mutate(run.id);
                }}
              >
                Generate report
              </Button>
            </li>
          ))}
        </ul>
        {completed.length > shown && (
          <div className="mt-3 flex items-center justify-between gap-2 text-xs text-muted-foreground">
            <p>
              Showing {shown} of {completed.length} completed queries.
            </p>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                setShown((count) => count + COMPLETED_PAGE_SIZE);
              }}
            >
              Show more
            </Button>
          </div>
        )}
      </>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Reports</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Generate a Markdown decision report for any completed query. Reports include an executive
          summary, recommendation, evidence table, risk matrix, evaluation scores, and a citation
          appendix.
        </p>
        {/* OD-04 (FE-045): no endpoint lists a project's reports (C-18), so the page says so. */}
        <p className="mt-1 text-sm text-muted-foreground">
          This page does not list past reports. A generated report is shown here until you leave or
          reload the page; download it to keep a copy.
        </p>
      </div>
      {error !== null && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <h2 className="sr-only">Generate a report</h2>
      <Card>
        <CardHeader>
          <CardTitle>Completed queries</CardTitle>
        </CardHeader>
        <CardContent>{completedQueries()}</CardContent>
      </Card>

      {report !== null && (
        <Card>
          <CardHeader>
            <CardTitle>{report.title}</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <a
              className="inline-block rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90 focus-visible:outline-2 focus-visible:outline-offset-2"
              href={reportDownloadUrl(report.id)}
              download
            >
              Download Markdown
            </a>
            {/* The report's own "#" headings sit below this card's title (FE-033). */}
            <Markdown headingOffset={3}>{report.markdown_content}</Markdown>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
