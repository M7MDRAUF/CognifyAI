import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { Evaluation } from "@/lib/types/query";
import { formatScore } from "@/lib/utils/format";

const METRICS: { key: keyof Omit<Evaluation, "explanation">; label: string }[] = [
  { key: "answer_relevance", label: "Answer relevance" },
  { key: "faithfulness", label: "Faithfulness" },
  { key: "citation_accuracy", label: "Citation accuracy" },
  { key: "context_sufficiency", label: "Context sufficiency" },
  { key: "hallucination_risk", label: "Hallucination risk" },
];

export function EvaluationPanel({ evaluation }: { evaluation: Evaluation | null }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Evaluation</CardTitle>
      </CardHeader>
      <CardContent>
        {evaluation === null ? (
          <p className="text-sm text-muted-foreground">Evaluation is not available for this run.</p>
        ) : (
          <div className="space-y-3">
            <dl className="grid grid-cols-2 gap-2 text-sm">
              {METRICS.map((metric) => (
                <div key={metric.key} className="flex justify-between gap-2">
                  <dt className="text-muted-foreground">{metric.label}</dt>
                  <dd className="font-medium">{formatScore(evaluation[metric.key])}</dd>
                </div>
              ))}
            </dl>
            <p className="text-sm text-muted-foreground">{evaluation.explanation}</p>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
