"use client";

import { useQuery } from "@tanstack/react-query";
import { notFound } from "next/navigation";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError } from "@/lib/api/client";
import { getProject } from "@/lib/api/projects";
import { formatDateTime } from "@/lib/utils/dates";

export function ProjectOverview({ projectId }: { projectId: string }) {
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => getProject(projectId),
    retry: (_, err) => !(err instanceof ApiError && err.status >= 400 && err.status < 500),
  });

  if (isLoading) {
    return (
      <div className="space-y-6">
        <div className="animate-pulse space-y-2">
          <div className="h-8 w-48 rounded bg-muted" />
          <div className="h-4 w-64 rounded bg-muted" />
        </div>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="animate-pulse rounded-lg border bg-muted h-24" />
          ))}
        </div>
      </div>
    );
  }
  if (isError || data === undefined) {
    if (error instanceof ApiError && (error.status === 404 || error.status === 422)) {
      notFound();
    }
    return (
      <p role="alert" className="text-destructive">
        {error instanceof Error ? error.message : "Failed to load project."}
      </p>
    );
  }

  const metrics: { label: string; value: string }[] = [
    { label: "Documents", value: String(data.stats.document_count) },
    { label: "Chunks", value: String(data.stats.chunk_count) },
    { label: "Indexed vectors", value: String(data.stats.vector_count) },
    { label: "Last query", value: formatDateTime(data.stats.last_query_at) },
  ];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold tracking-tight">{data.name}</h1>
        {data.objective !== "" && (
          <p className="text-muted-foreground">Objective: {data.objective}</p>
        )}
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {metrics.map((metric) => (
          <Card key={metric.label}>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm text-muted-foreground">{metric.label}</CardTitle>
            </CardHeader>
            <CardContent>
              <p className="text-2xl font-semibold">{metric.value}</p>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
