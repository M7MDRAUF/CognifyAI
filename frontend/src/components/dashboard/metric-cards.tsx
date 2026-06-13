import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { EvaluationSummary } from "@/lib/types/evaluation";
import { formatScore } from "@/lib/utils/format";

function metricList(summary: EvaluationSummary): { label: string; value: string }[] {
  const latency =
    summary.average_latency_ms === null
      ? "—"
      : `${String(Math.round(summary.average_latency_ms))} ms`;
  const tokens =
    summary.average_token_usage === null ? "—" : String(Math.round(summary.average_token_usage));
  return [
    { label: "Queries", value: String(summary.query_count) },
    { label: "Avg. relevance", value: formatScore(summary.average_answer_relevance) },
    { label: "Avg. faithfulness", value: formatScore(summary.average_faithfulness) },
    { label: "Avg. citation accuracy", value: formatScore(summary.average_citation_accuracy) },
    { label: "Avg. latency", value: latency },
    { label: "Avg. tokens", value: tokens },
    { label: "Retrieval hits", value: String(summary.retrieval_hit_count) },
    { label: "Agent failures", value: String(summary.agent_failure_count) },
  ];
}

export function MetricCards({ summary }: { summary: EvaluationSummary }) {
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {metricList(summary).map((metric) => (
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
  );
}
