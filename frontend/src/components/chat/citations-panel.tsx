import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { Citation } from "@/lib/types/query";

export function CitationsPanel({ citations }: { citations: Citation[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Citations</CardTitle>
      </CardHeader>
      <CardContent>
        {citations.length === 0 ? (
          <p className="text-sm text-muted-foreground">No citations were produced.</p>
        ) : (
          <ul className="space-y-3">
            {citations.map((citation) => (
              <li key={citation.citation_key} className="text-sm">
                <span className="font-medium">[{citation.citation_key}]</span>{" "}
                {citation.source_filename}
                {citation.page_number !== null && ` p.${String(citation.page_number)}`}
                <blockquote className="mt-1 border-l-2 pl-3 text-muted-foreground">
                  {citation.snippet}
                </blockquote>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
