import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { RecentQuery } from "@/lib/types/evaluation";
import { formatDateTime } from "@/lib/utils/dates";
import { formatScore } from "@/lib/utils/format";

export function RecentQueriesTable({ queries }: { queries: RecentQuery[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Recent queries</CardTitle>
      </CardHeader>
      <CardContent>
        {queries.length === 0 ? (
          <p className="text-sm text-muted-foreground">No queries yet.</p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b text-left text-muted-foreground">
                <th className="py-2 pr-4 font-medium">Question</th>
                <th className="py-2 pr-4 font-medium">Status</th>
                <th className="py-2 pr-4 font-medium">Relevance</th>
                <th className="py-2 font-medium">When</th>
              </tr>
            </thead>
            <tbody>
              {queries.map((query) => (
                <tr key={query.query_run_id} className="border-b">
                  <td className="py-2 pr-4">{query.question}</td>
                  <td className="py-2 pr-4">{query.status}</td>
                  <td className="py-2 pr-4">{formatScore(query.answer_relevance)}</td>
                  <td className="py-2">{formatDateTime(query.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </CardContent>
    </Card>
  );
}
