const EVENTS_MODE = process.env.NEXT_PUBLIC_EVENTS_MODE ?? "sse";

/**
 * Privacy indicator (PRD 9.4): tells the user that retrieved context leaves the
 * machine for the external LLM. Hidden only when running in fake/dry-run mode.
 */
export function ExternalLlmIndicator() {
  if (EVENTS_MODE === "off") {
    return null;
  }
  return (
    <p className="rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-300">
      Heads up: your question and the retrieved document excerpts are sent to the configured
      external LLM API to produce the answer.
    </p>
  );
}
