"use client";

import { useQuery } from "@tanstack/react-query";

import { DocumentTable } from "@/components/documents/document-table";
import { UploadDropzone } from "@/components/documents/upload-dropzone";
import { IngestionPrivacyNotice } from "@/components/privacy/data-processing-notice";
import { listDocuments } from "@/lib/api/documents";
import { useLlmConfig } from "@/lib/hooks/use-llm-config";

const PROCESSING_STATES = new Set(["uploaded", "processing"]);

export function DocumentsView({ projectId }: { projectId: string }) {
  // Uploading is the moment a user decides to hand over a document, so it is where the
  // destination of its text belongs — the chat notice arrives far too late.
  const capability = useLlmConfig();
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ["documents", projectId],
    queryFn: () => listDocuments(projectId),
    // Poll while any document is still being processed so the table updates live.
    refetchInterval: (query) => {
      const documents = query.state.data;
      if (documents === undefined) {
        return false;
      }
      return documents.some((document) => PROCESSING_STATES.has(document.status)) ? 2000 : false;
    },
  });

  return (
    <section className="space-y-6">
      <IngestionPrivacyNotice llmConfig={capability.config} capabilityStatus={capability.status} />
      {/* Held shut only while the lookup is genuinely in flight. A *failed* lookup releases
          it: the notice hedges honestly in that state, and the query is never retried, so
          locking on error would disable uploads for the life of the page. */}
      <UploadDropzone projectId={projectId} disabled={capability.status === "pending"} />
      {isLoading && <p className="text-muted-foreground">Loading documents…</p>}
      {isError && (
        <p role="alert" className="text-destructive">
          {error instanceof Error ? error.message : "Failed to load documents."}
        </p>
      )}
      {data !== undefined && <DocumentTable projectId={projectId} documents={data} />}
    </section>
  );
}
