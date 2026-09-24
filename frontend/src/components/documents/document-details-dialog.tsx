"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { StatusBadge } from "@/components/documents/status-badge";
import type { ProjectDocument } from "@/lib/types/document";
import { formatBytes } from "@/lib/utils/format";
import { LocalTime } from "@/components/ui/local-time";

interface DocumentDetailsDialogProps {
  document: ProjectDocument;
}

export function DocumentDetailsDialog({ document }: DocumentDetailsDialogProps) {
  const [open, setOpen] = useState(false);

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <button
          type="button"
          className="font-medium text-left hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:rounded-sm"
        >
          {document.original_filename}
        </button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{document.original_filename}</DialogTitle>
        </DialogHeader>
        <dl className="space-y-3 text-sm">
          <div className="flex justify-between gap-4">
            <dt className="text-muted-foreground">Status</dt>
            <dd>
              <StatusBadge status={document.status} />
            </dd>
          </div>
          <div className="flex justify-between gap-4">
            <dt className="text-muted-foreground">Size</dt>
            <dd>{formatBytes(document.file_size_bytes)}</dd>
          </div>
          <div className="flex justify-between gap-4">
            <dt className="text-muted-foreground">Type</dt>
            <dd>{document.mime_type}</dd>
          </div>
          <div className="flex justify-between gap-4">
            <dt className="text-muted-foreground">Uploaded</dt>
            <dd>
              <LocalTime iso={document.created_at} />
            </dd>
          </div>
          {document.error_message !== null && (
            <div className="flex flex-col gap-1">
              <dt className="text-muted-foreground">Error</dt>
              <dd className="text-destructive text-xs">{document.error_message}</dd>
            </div>
          )}
        </dl>
        <div className="flex justify-end">
          <Button
            variant="outline"
            onClick={() => {
              setOpen(false);
            }}
          >
            Close
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
