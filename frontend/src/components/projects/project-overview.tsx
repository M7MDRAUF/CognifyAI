"use client";

import { useQuery } from "@tanstack/react-query";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { getProject } from "@/lib/api/projects";
import { formatDateTime } from "@/lib/utils/dates";

export function ProjectOverview({ projectId }: { projectId: string }) {
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => getProject(projectId),
  });

  if (isLoading) {
    return <p className="text-muted-foreground">Loading project…</p>;
  }
  if (isError || data === undefined) {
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
