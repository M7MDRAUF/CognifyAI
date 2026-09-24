"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { ApiError } from "@/lib/api/client";
import { deleteDocument } from "@/lib/api/documents";

interface DeleteDocumentDialogProps {
  documentId: string;
  documentName: string;
  projectId: string;
}

export function DeleteDocumentDialog({
  documentId,
  documentName,
  projectId,
}: DeleteDocumentDialogProps) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: () => deleteDocument(documentId),
    onSuccess: () => {
      setOpen(false);
    },
    onError: (cause: unknown) => {
      setError(cause instanceof ApiError ? cause.message : "Could not delete the document.");
    },
    // The delete commits before the vector store is cleaned, so a 503 can follow a delete that
    // already happened: the list is re-read either way.
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["documents", projectId] }),
  });

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        // Every opening starts clean; a failure from an earlier attempt is not this one's (FE-027).
        if (next) {
          setError(null);
        }
        setOpen(next);
      }}
    >
      <DialogTrigger asChild>
        <Button variant="ghost" size="sm" aria-label={`Delete ${documentName}`}>
          Delete
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete document</DialogTitle>
          <DialogDescription>
            This permanently deletes &ldquo;{documentName}&rdquo; and its indexed chunks. This
            cannot be undone.
          </DialogDescription>
        </DialogHeader>
        {error !== null && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        <DialogFooter>
          <Button
            variant="outline"
            onClick={() => {
              setOpen(false);
            }}
          >
            Cancel
          </Button>
          <Button
            variant="destructive"
            disabled={mutation.isPending}
            onClick={() => {
              mutation.mutate();
            }}
          >
            {mutation.isPending ? "Deleting…" : "Delete permanently"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
