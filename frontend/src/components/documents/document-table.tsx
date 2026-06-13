"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";

import { StatusBadge } from "@/components/documents/status-badge";
import { Button } from "@/components/ui/button";
import { deleteDocument, reindexDocument } from "@/lib/api/documents";
import type { ProjectDocument } from "@/lib/types/document";
import { formatBytes } from "@/lib/utils/format";

interface DocumentTableProps {
  projectId: string;
  documents: ProjectDocument[];
}

export function DocumentTable({ projectId, documents }: DocumentTableProps) {
  const queryClient = useQueryClient();
  const invalidate = () => queryClient.invalidateQueries({ queryKey: ["documents", projectId] });

  const reindex = useMutation({
    mutationFn: reindexDocument,
    onSuccess: invalidate,
  });
  const remove = useMutation({
    mutationFn: deleteDocument,
    onSuccess: invalidate,
  });

  if (documents.length === 0) {
    return <p className="text-muted-foreground">No documents uploaded yet.</p>;
  }

  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="border-b text-left text-muted-foreground">
          <th className="py-2 pr-4 font-medium">Name</th>
          <th className="py-2 pr-4 font-medium">Size</th>
          <th className="py-2 pr-4 font-medium">Status</th>
          <th className="py-2 font-medium">Actions</th>
        </tr>
      </thead>
      <tbody>
        {documents.map((document) => (
          <tr key={document.id} className="border-b">
            <td className="py-2 pr-4">
              <span className="font-medium">{document.original_filename}</span>
              {document.error_message !== null && (
                <span className="block text-xs text-destructive">{document.error_message}</span>
              )}
            </td>
            <td className="py-2 pr-4">{formatBytes(document.file_size_bytes)}</td>
            <td className="py-2 pr-4">
              <StatusBadge status={document.status} />
            </td>
            <td className="py-2">
              <div className="flex gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={reindex.isPending || document.status === "processing"}
                  onClick={() => {
                    reindex.mutate(document.id);
                  }}
                >
                  Reindex
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  aria-label={`Delete ${document.original_filename}`}
                  disabled={remove.isPending}
                  onClick={() => {
                    remove.mutate(document.id);
                  }}
                >
                  Delete
                </Button>
              </div>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
