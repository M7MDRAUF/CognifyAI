import { CircleSlash } from "lucide-react";

/**
 * The insufficient-evidence state (REQ-UX-06), distinct from an answer: the server abstained, ran
 * no synthesis agent, and its summary says why. Shown above the nine sections, which still
 * list what is missing and who reviews it.
 */
export function AbstentionState({ summary }: { summary: string }) {
  return (
    <div
      role="status"
      aria-label="Insufficient evidence"
      className="space-y-1 rounded-md border-2 border-dashed p-4 text-sm"
    >
      {/* A heading, so moving by headings reaches it before the analysis (PH-DEF-040). */}
      <h3 className="flex items-center gap-2 font-semibold">
        <CircleSlash aria-hidden="true" className="size-4" />
        Insufficient evidence: no procedure answer
      </h3>
      <p>{summary}</p>
    </div>
  );
}
