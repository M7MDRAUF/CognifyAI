"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import ReactMarkdown from "react-markdown";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError } from "@/lib/api/client";
import { listQueries } from "@/lib/api/queries";
import { generateReport, reportDownloadUrl } from "@/lib/api/reports";
import type { Report } from "@/lib/types/report";
import { formatDateTime } from "@/lib/utils/dates";

export function ReportsView({ projectId }: { projectId: string }) {
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);

  const queries = useQuery({
    queryKey: ["queries", projectId],
    queryFn: () => listQueries(projectId),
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
  });

  const completed = (queries.data ?? []).filter((run) => run.status === "completed");

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-semibold tracking-tight">Reports</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Generate a Markdown decision report for any completed query. Reports include an executive
          summary, recommendation, evidence table, risk matrix, evaluation scores, and a citation
          appendix.
        </p>
      </div>
      {error !== null && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <Card>
        <CardHeader>
          <CardTitle>Completed queries</CardTitle>
        </CardHeader>
        <CardContent>
          {completed.length === 0 ? (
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
          ) : (
            <ul className="space-y-2">
              {completed.map((run) => (
                <li key={run.id} className="flex items-center justify-between gap-4 text-sm">
                  <span>
                    {run.question}{" "}
                    <span className="text-muted-foreground">
                      ({formatDateTime(run.created_at)})
                    </span>
                  </span>
                  <Button
                    size="sm"
                    disabled={mutation.isPending}
                    onClick={() => {
                      mutation.mutate(run.id);
                    }}
                  >
                    Generate report
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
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
            <div className="prose prose-sm max-w-none dark:prose-invert">
              <ReactMarkdown>{report.markdown_content}</ReactMarkdown>
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
