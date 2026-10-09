import { CitedText } from "@/components/pharma/evidence-citation-card";
import { LifecycleBadge } from "@/components/pharma/lifecycle-badge";
import type { EvidenceAnchor, PharmaRun } from "@/lib/types/pharma";

type Excluded = PharmaRun["excluded_evidence"][number];

/** The server's label for model-reported items, never merged into the rules' list (REQ-CON-02). */
export const MODEL_REPORTED_LABEL = "Reported by the analysis model:";

const REASON_WORDS: Readonly<Record<Excluded["reason"], string>> = {
  superseded: "superseded",
  retired: "retired",
  draft: "draft",
  lower_revision: "a lower revision",
  superseded_by_effective: "superseded by an effective revision",
  filter_mismatch: "outside the filters",
};

function words(value: string): string {
  const spaced = value.replace(/_/g, " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

interface Version {
  anchor: EvidenceAnchor;
  use: string;
}

/** Every version of `documentNumber` the run cited or excluded: cited first, in citation order. */
function versionsOf(documentNumber: string, run: PharmaRun): Version[] {
  const cited = run.response.evidence_and_citations
    .filter((item) => item.anchor.document_number === documentNumber)
    .map((item) => ({ anchor: item.anchor, use: `Cited as ${item.citation_key}` }));
  const excluded = run.excluded_evidence
    .filter((item) => item.anchor.document_number === documentNumber)
    .map((item) => ({ anchor: item.anchor, use: `Excluded: ${REASON_WORDS[item.reason]}` }));
  return [...cited, ...excluded];
}

/**
 * The conflicts the rules found, each with the versions it involves side by side (REQ-UX-06):
 * revision, lifecycle, section and whether the run cited or excluded it. The conflicts the
 * analysis model reported follow under their own label.
 */
export function ConflictComparison({
  run,
  citationKeys,
}: {
  run: PharmaRun;
  citationKeys: ReadonlySet<string>;
}) {
  const { deterministic, model_reported: reported } = run.response.conflicts_or_ambiguities;
  const shown = reported.filter((text) => text.trim() !== "");
  if (deterministic.length === 0 && shown.length === 0) {
    return <p className="text-sm text-muted-foreground">None identified.</p>;
  }
  return (
    <div className="space-y-4 text-sm">
      {deterministic.map((conflict, index) => (
        <div key={`${String(index)}-${conflict.kind}`} className="space-y-2">
          <p>
            <span className="font-medium">{words(conflict.kind)}</span>:{" "}
            <CitedText text={conflict.description} keys={citationKeys} />
          </p>
          {conflict.document_numbers.map((number) => {
            const versions = versionsOf(number, run);
            return (
              versions.length > 0 && (
                <div key={number} className="overflow-x-auto">
                  <table aria-label={`Versions of ${number}`} className="w-full text-left">
                    <thead>
                      <tr className="border-b text-muted-foreground">
                        <th className="py-1 pr-3 font-medium">Revision</th>
                        <th className="py-1 pr-3 font-medium">Lifecycle</th>
                        {/* Below sm the section yields its width to the use column; each evidence
                            card still states it (PH-DEF-015). */}
                        <th className="hidden py-1 pr-3 font-medium sm:table-cell">Section</th>
                        <th className="py-1 font-medium">In this answer</th>
                      </tr>
                    </thead>
                    <tbody>
                      {versions.map(({ anchor, use }) => (
                        <tr key={anchor.chunk_id} className="border-b">
                          <td className="py-1 pr-3">{anchor.revision}</td>
                          <td className="py-1 pr-3">
                            <LifecycleBadge status={anchor.lifecycle_status} />
                          </td>
                          <td className="hidden py-1 pr-3 sm:table-cell">{anchor.section}</td>
                          <td className="py-1">{use}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )
            );
          })}
        </div>
      ))}
      {shown.length > 0 && (
        <div>
          <p className="font-medium">{MODEL_REPORTED_LABEL}</p>{" "}
          <ul className="list-disc space-y-1 pl-5">
            {shown.map((text, index) => (
              <li key={`${String(index)}-${text.slice(0, 24)}`}>
                <CitedText text={text} keys={citationKeys} />
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
