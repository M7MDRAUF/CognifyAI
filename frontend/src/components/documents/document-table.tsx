"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { DeleteDocumentDialog } from "@/components/documents/delete-document-dialog";
import { DocumentDetailsDialog } from "@/components/documents/document-details-dialog";
import { StatusBadge } from "@/components/documents/status-badge";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api/client";
import { reindexDocument } from "@/lib/api/documents";
import type { ProjectDocument } from "@/lib/types/document";
import { formatBytes } from "@/lib/utils/format";

interface DocumentTableProps {
  projectId: string;
  documents: ProjectDocument[];
}

export function DocumentTable({ projectId, documents }: DocumentTableProps) {
  const queryClient = useQueryClient();
  const invalidate = () => queryClient.invalidateQueries({ queryKey: ["documents", projectId] });

  // A failed reindex is shown in its own row (FE-026, Probe P-31); it was silent before.
  const [reindexError, setReindexError] = useState<{ documentId: string; message: string } | null>(
    null,
  );

  const reindex = useMutation({
    mutationFn: reindexDocument,
    onMutate: () => {
      setReindexError(null);
    },
    onSuccess: invalidate,
    onError: (cause: unknown, documentId: string) => {
      setReindexError({
        documentId,
        message: cause instanceof ApiError ? cause.message : "The request failed.",
      });
    },
  });

  if (documents.length === 0) {
    return <p className="text-muted-foreground">No documents uploaded yet.</p>;
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b text-left text-muted-foreground">
            <th className="py-2 pr-4 font-medium">Name</th>
            <th className="py-2 pr-4 font-medium hidden sm:table-cell">Size</th>
            <th className="py-2 pr-4 font-medium">Status</th>
            <th className="py-2 font-medium">Actions</th>
          </tr>
        </thead>
        <tbody>
          {documents.map((document) => (
            <tr key={document.id} className="border-b">
              <td className="py-2 pr-4 max-w-[200px]">
                <DocumentDetailsDialog document={document} />
                {document.error_message !== null && (
                  <span className="block text-xs text-destructive">{document.error_message}</span>
                )}
              </td>
              <td className="py-2 pr-4 hidden sm:table-cell">
                {formatBytes(document.file_size_bytes)}
              </td>
              <td className="py-2 pr-4">
                <StatusBadge status={document.status} />
              </td>
              <td className="py-2">
                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={
                      (reindex.isPending && reindex.variables === document.id) ||
                      document.status === "processing"
                    }
                    onClick={() => {
                      reindex.mutate(document.id);
                    }}
                  >
                    Reindex
                  </Button>
                  <DeleteDocumentDialog
                    documentId={document.id}
                    documentName={document.original_filename}
                    projectId={projectId}
                  />
                </div>
                {reindexError?.documentId === document.id && (
                  <p role="alert" className="mt-1 text-xs text-destructive">
                    Could not reindex {document.original_filename}. {reindexError.message}
                  </p>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
