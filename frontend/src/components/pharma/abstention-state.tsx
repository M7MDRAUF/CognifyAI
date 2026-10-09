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
      <p className="flex items-center gap-2 font-semibold">
        <CircleSlash aria-hidden="true" className="size-4" />
        Insufficient evidence: no procedure answer
      </p>
      <p>{summary}</p>
    </div>
  );
}
