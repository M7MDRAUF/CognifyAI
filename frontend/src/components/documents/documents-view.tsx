"use client";

import { useQuery } from "@tanstack/react-query";

import { DocumentTable } from "@/components/documents/document-table";
import { UploadDropzone } from "@/components/documents/upload-dropzone";
import { listDocuments } from "@/lib/api/documents";

const PROCESSING_STATES = new Set(["uploaded", "processing"]);

export function DocumentsView({ projectId }: { projectId: string }) {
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
      <UploadDropzone projectId={projectId} />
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
