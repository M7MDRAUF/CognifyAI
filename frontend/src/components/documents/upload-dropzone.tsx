"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api/client";
import { uploadDocument } from "@/lib/api/documents";
import { useSubmitLock } from "@/lib/hooks/use-submit-lock";
import { ALLOWED_EXTENSIONS, validateFileForUpload } from "@/lib/utils/validation";
import { cn } from "@/lib/utils";

interface UploadDropzoneProps {
  projectId: string;
  /**
   * Holds the control shut while the surface above it cannot yet say where a document's text
   * is sent. Uploading is the moment the decision is made and it is irreversible once the
   * chunks have been embedded, so the disclosure has to land first (V6 §1).
   */
  disabled?: boolean;
}

export function UploadDropzone({ projectId, disabled = false }: UploadDropzoneProps) {
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const submitLock = useSubmitLock();

  const mutation = useMutation({
    mutationFn: (file: File) => uploadDocument(projectId, file),
    onSuccess: async () => {
      setError(null);
      await queryClient.invalidateQueries({ queryKey: ["documents", projectId] });
    },
    onError: (cause: unknown) => {
      setError(cause instanceof ApiError ? cause.message : "Upload failed.");
    },
    onSettled: submitLock.release,
  });

  const handleFiles = (files: FileList | null) => {
    // Checked here rather than only on the button: a drop lands on the region, which has no
    // disabled state of its own, so the button alone would leave the drag-and-drop path open.
    if (disabled) {
      return;
    }
    if (files === null || files.length === 0) {
      return;
    }
    const file = files[0];
    if (file === undefined) {
      return;
    }
    const validation = validateFileForUpload(file);
    if (!validation.ok) {
      setError(validation.error);
      return;
    }
    // A drop lands on the region whatever the button's state, so the lock is what refuses a
    // second upload while one is in flight (FE-021).
    if (!submitLock.acquire()) {
      setError("An upload is already in progress. Wait for it to finish, then add the next file.");
      return;
    }
    setError(null);
    mutation.mutate(file);
  };

  const handleDragEnter = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setIsDragging(true);
  };

  const handleDragOver = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setIsDragging(true);
  };

  const handleDragLeave = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setIsDragging(false);
  };

  const handleDrop = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setIsDragging(false);
    handleFiles(event.dataTransfer.files);
  };

  const accept = ALLOWED_EXTENSIONS.map((extension) => `.${extension}`).join(",");

  return (
    <div
      role="region"
      aria-label="Upload area"
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className={cn(
        "rounded-lg border border-dashed p-6 text-center transition-colors",
        isDragging && !disabled && "border-primary bg-primary/5",
        disabled && "opacity-60",
      )}
    >
      <p className="text-sm text-muted-foreground">
        {isDragging && !disabled
          ? "Drop your file here"
          : "Drag and drop a file here, or click to browse. PDF, TXT, Markdown, DOCX, CSV, or XLSX (max 25 MB)."}
      </p>
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        className="sr-only"
        aria-label="Upload document"
        disabled={disabled}
        onChange={(event) => {
          handleFiles(event.target.files);
          event.target.value = "";
        }}
      />
      <Button
        className="mt-4"
        disabled={disabled || mutation.isPending}
        onClick={() => inputRef.current?.click()}
      >
        {mutation.isPending ? "Uploading…" : "Choose file"}
      </Button>
      {error !== null && (
        <p role="alert" className="mt-3 text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
